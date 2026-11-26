import os
import sys
import tempfile
import unittest


_test_root = tempfile.TemporaryDirectory()
os.environ['DATABASE_PATH'] = os.path.join(_test_root.name, 'import.db')
os.environ['SEED_DEMO_DATA'] = 'true'
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import app as factory


class FactoryFlowWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.db_root = tempfile.TemporaryDirectory()
        factory.DB = os.path.join(self.db_root.name, 'factory.db')
        factory.app.config.update(TESTING=True, SECRET_KEY='test-secret')
        factory.init_db()
        self.client = factory.app.test_client()
        self.csrf = self._get_csrf()

    def tearDown(self):
        self.db_root.cleanup()

    def _get_csrf(self):
        self.client.get('/login')
        with self.client.session_transaction() as session:
            return session['_csrf_token']

    def _post(self, path, data=None, follow_redirects=False):
        payload = dict(data or {})
        payload['csrf_token'] = self.csrf
        return self.client.post(path, data=payload, follow_redirects=follow_redirects)

    def _login(self, username, password):
        with self.client.session_transaction() as session:
            is_logged_in = bool(session.get('uid'))
        if is_logged_in:
            self._post('/logout')
        self.csrf = self._get_csrf()
        response = self._post('/login', {'username': username, 'password': password})
        self.assertIn(response.status_code, (302, 303))
        with self.client.session_transaction() as session:
            self.csrf = session['_csrf_token']
        return response

    def _create_order(self, username='salesA'):
        self._login(username, 'sales123')
        conn = factory.db()
        customer_id = conn.execute('SELECT id FROM customers ORDER BY id LIMIT 1').fetchone()['id']
        product_id = conn.execute('SELECT id FROM products ORDER BY id LIMIT 1').fetchone()['id']
        conn.close()
        self._post('/orders/create', {
            'customer_id': customer_id,
            'product_id': product_id,
            'qty': 2,
            'note': 'Automated test',
        })
        conn = factory.db()
        order_id = conn.execute('SELECT MAX(id) id FROM orders').fetchone()['id']
        conn.close()
        return order_id

    def test_login_logout_and_csrf_protection(self):
        response = self.client.get('/login')
        self.assertEqual(response.status_code, 200)
        self.assertIn(b'/static/style.css', response.data)
        self.assertNotIn(b'{{ url_for', response.data)
        css = self.client.get('/static/style.css')
        self.assertEqual(css.status_code, 200)
        self.assertIn(b'.login-card', css.data)
        self.assertIn(b'.sidebar', css.data)
        css.close()
        self._login('owner', 'owner123')
        self.assertEqual(self.client.get('/dashboard').status_code, 200)
        response = self.client.post('/logout')
        self.assertEqual(response.status_code, 400)
        self._post('/logout')
        self.assertEqual(self.client.get('/dashboard').status_code, 302)

    def test_sales_role_cannot_open_admin_invoice_register(self):
        self._login('salesA', 'sales123')
        response = self.client.get('/invoices')
        self.assertEqual(response.status_code, 302)
        self.assertIn('/dashboard', response.headers['Location'])

    def test_order_approval_creates_one_invoice_and_audit_entry(self):
        order_id = self._create_order()
        self._login('admin', 'admin123')
        self._post(f'/orders/{order_id}/approve')
        self._post(f'/orders/{order_id}/approve')
        conn = factory.db()
        self.assertEqual(conn.execute('SELECT COUNT(*) n FROM invoices WHERE order_id=?', (order_id,)).fetchone()['n'], 1)
        self.assertEqual(conn.execute('SELECT status FROM orders WHERE id=?', (order_id,)).fetchone()['status'], 'Approved')
        self.assertGreater(conn.execute("SELECT COUNT(*) n FROM audit_log WHERE entity='Order' AND entity_id=?", (str(order_id),)).fetchone()['n'], 0)
        conn.close()

    def test_sales_can_edit_own_unapproved_order(self):
        order_id = self._create_order()
        self.assertEqual(self.client.get(f'/orders/{order_id}/edit').status_code, 200)
        conn = factory.db()
        customer_id = conn.execute('SELECT id FROM customers ORDER BY id DESC LIMIT 1').fetchone()['id']
        product_id = conn.execute('SELECT id FROM products ORDER BY id LIMIT 1').fetchone()['id']
        conn.close()
        self._post(f'/orders/{order_id}/edit', {
            'customer_id': customer_id,
            'product_id': product_id,
            'qty': 4,
            'note': 'Edited order',
        })
        conn = factory.db()
        self.assertEqual(conn.execute('SELECT qty FROM order_items WHERE order_id=?', (order_id,)).fetchone()['qty'], 4)
        conn.close()

    def test_production_consumes_material_and_adds_finished_stock(self):
        self._login('production', 'prod123')
        conn = factory.db()
        bom = conn.execute('SELECT material_id, qty FROM bom_items WHERE product_id=1').fetchall()
        before_material = factory.qty_balance(conn, material_id=bom[0]['material_id'])
        before_product = factory.qty_balance(conn, product_id=1)
        payload = {'product_id': 1, 'expected_output': 200, 'actual_output': 190}
        payload.update({f'material_{row["material_id"]}': row['qty'] for row in bom})
        conn.close()
        self._post('/production/create', payload)
        conn = factory.db()
        self.assertEqual(factory.qty_balance(conn, material_id=bom[0]['material_id']), before_material - factory.dec(bom[0]['qty']))
        self.assertEqual(factory.qty_balance(conn, product_id=1), before_product + 190)
        conn.close()

    def test_purchase_order_receipt_updates_material_stock(self):
        self._login('production', 'prod123')
        conn = factory.db()
        supplier_id = conn.execute('SELECT id FROM suppliers ORDER BY id LIMIT 1').fetchone()['id']
        material_id = conn.execute('SELECT id FROM materials ORDER BY id LIMIT 1').fetchone()['id']
        before = factory.qty_balance(conn, material_id=material_id)
        conn.close()
        self._post('/purchase-orders/create', {
            'supplier_id': supplier_id,
            'material_id': material_id,
            'ordered_qty': '7.5',
            'expected_rate': '42',
            'note': 'Test PO',
        })
        conn = factory.db()
        po_id = conn.execute('SELECT MAX(id) id FROM purchase_orders').fetchone()['id']
        conn.close()
        self._post(f'/purchase-orders/{po_id}/receive', {'qty': '7.5', 'rate': '42'})
        conn = factory.db()
        self.assertEqual(factory.qty_balance(conn, material_id=material_id), before + factory.dec('7.5'))
        self.assertEqual(conn.execute('SELECT status FROM purchase_orders WHERE id=?', (po_id,)).fetchone()['status'], 'Received')
        conn.close()

    def test_stock_adjustment_and_dispatch_update_ledger_balances(self):
        order_id = self._create_order()
        self._login('admin', 'admin123')
        conn = factory.db()
        stock_before = factory.qty_balance(conn, product_id=1)
        conn.close()
        self._post(f'/orders/{order_id}/approve')
        self._post('/inventory/adjust', {
            'item_type': 'product',
            'item_id': 1,
            'direction': 'ADJUST_IN',
            'qty': '3',
            'note': 'Count verification',
        })
        conn = factory.db()
        stock_after_adjustment = factory.qty_balance(conn, product_id=1)
        invoice_id = conn.execute('SELECT id FROM invoices WHERE order_id=?', (order_id,)).fetchone()['id']
        conn.close()
        self.assertEqual(stock_after_adjustment, stock_before + 3)
        self._post(f'/invoices/{invoice_id}/dispatch', {'qty': '2'})
        conn = factory.db()
        self.assertEqual(factory.qty_balance(conn, product_id=1), stock_before + 1)
        self.assertEqual(conn.execute('SELECT status FROM orders WHERE id=?', (order_id,)).fetchone()['status'], 'Dispatched')
        conn.close()

    def test_invoice_payment_reports_and_print_page(self):
        order_id = self._create_order()
        self._login('admin', 'admin123')
        self._post(f'/orders/{order_id}/approve')
        conn = factory.db()
        invoice = conn.execute('SELECT * FROM invoices WHERE order_id=?', (order_id,)).fetchone()
        conn.close()
        response = self._post('/payments/create', {
            'invoice_id': invoice['id'],
            'amount': '10',
            'mode': 'UPI',
            'reference_no': 'TEST-REF',
        })
        self.assertIn(response.status_code, (302, 303))
        self._login('auditor', 'audit123')
        self.assertEqual(self.client.get('/reports').status_code, 200)
        self.assertIn(b'TAX INVOICE', self.client.get(f'/invoice/{invoice["id"]}.pdf').data)
        self.assertEqual(self.client.get('/reports/sales.csv').mimetype, 'text/csv')
        self.assertEqual(self.client.get('/reports/production.csv').mimetype, 'text/csv')
        self.assertEqual(self.client.get('/reports/inventory.csv').mimetype, 'text/csv')
        self.assertEqual(self.client.get('/reports/payments.csv').mimetype, 'text/csv')

    def test_core_pages_render_for_owner(self):
        self._login('owner', 'owner123')
        for path in ('/dashboard', '/orders', '/customers', '/production', '/purchases', '/inventory', '/invoices', '/payments', '/reports', '/audit-log', '/users'):
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 200)

    def test_non_demo_bootstrap_creates_only_configured_owner(self):
        previous_db = factory.DB
        previous_seed = factory.SEED_DEMO_DATA
        previous_owner = os.environ.get('INITIAL_OWNER_USERNAME')
        previous_password = os.environ.get('INITIAL_OWNER_PASSWORD')
        try:
            factory.DB = os.path.join(self.db_root.name, 'production.db')
            factory.SEED_DEMO_DATA = False
            os.environ['INITIAL_OWNER_USERNAME'] = 'initial-owner'
            os.environ['INITIAL_OWNER_PASSWORD'] = 'a-unique-password-longer-than-12'
            factory.init_db()
            conn = factory.db()
            self.assertEqual(conn.execute('SELECT COUNT(*) n FROM users').fetchone()['n'], 1)
            self.assertEqual(conn.execute('SELECT COUNT(*) n FROM customers').fetchone()['n'], 0)
            self.assertEqual(conn.execute('SELECT COUNT(*) n FROM products').fetchone()['n'], 0)
            owner = conn.execute('SELECT username, role, password_hash FROM users').fetchone()
            self.assertEqual((owner['username'], owner['role']), ('initial-owner', 'Owner'))
            self.assertTrue(factory.check_password_hash(owner['password_hash'], 'a-unique-password-longer-than-12'))
            conn.close()
        finally:
            factory.DB = previous_db
            factory.SEED_DEMO_DATA = previous_seed
            if previous_owner is None:
                os.environ.pop('INITIAL_OWNER_USERNAME', None)
            else:
                os.environ['INITIAL_OWNER_USERNAME'] = previous_owner
            if previous_password is None:
                os.environ.pop('INITIAL_OWNER_PASSWORD', None)
            else:
                os.environ['INITIAL_OWNER_PASSWORD'] = previous_password


if __name__ == '__main__':
    unittest.main()
