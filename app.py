from datetime import datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from functools import wraps
import csv
import hmac
import io
import os
import re
import secrets
import sqlite3
import warnings

from flask import (
    Flask,
    flash,
    make_response,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash

APP_DIR = os.path.dirname(os.path.abspath(__file__))
INSTANCE_DIR = os.path.join(APP_DIR, 'instance')
os.makedirs(INSTANCE_DIR, exist_ok=True)
DB = os.environ.get('DATABASE_PATH') or os.path.join(INSTANCE_DIR, 'factory.db')
os.makedirs(os.path.dirname(os.path.abspath(DB)), exist_ok=True)


def _resolve_secret_key():
    env_key = os.environ.get('SECRET_KEY')
    if env_key:
        return env_key
    if os.environ.get('RENDER'):
        warnings.warn(
            'SECRET_KEY environment variable is not set; generating an ephemeral key.',
            RuntimeWarning,
            stacklevel=2,
        )
        return secrets.token_hex(32)
    key_file = os.path.join(INSTANCE_DIR, '.secret_key')
    if os.path.exists(key_file):
        with open(key_file, 'r', encoding='utf-8') as fh:
            stored = fh.read().strip()
            if stored:
                return stored
    generated = secrets.token_hex(32)
    with open(key_file, 'w', encoding='utf-8') as fh:
        fh.write(generated)
    return generated


app = Flask(__name__)
app.secret_key = _resolve_secret_key()
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE='Lax',
    SESSION_COOKIE_SECURE=os.environ.get('SESSION_COOKIE_SECURE', 'false').lower() in ('1', 'true', 'yes'),
)

FACTORY_NAME = os.environ.get('FACTORY_NAME', 'FactoryFlow Foods Pvt. Ltd.')
FACTORY_STATE = os.environ.get('FACTORY_STATE', 'Tamil Nadu')
FACTORY_GSTIN = os.environ.get('FACTORY_GSTIN', '33AAACF0000A1Z5')
FACTORY_ADDRESS = os.environ.get('FACTORY_ADDRESS', 'SIDCO Industrial Estate, Tiruchirappalli, Tamil Nadu')
SEED_DEMO_DATA = os.environ.get(
    'SEED_DEMO_DATA', 'false' if os.environ.get('RENDER') else 'true'
).lower() in ('1', 'true', 'yes')

VALID_ROLES = ('Owner', 'Admin', 'Sales', 'Production', 'Auditor')
SALES_ROLES = ('Sales', 'Salesman')
GSTIN_RE = re.compile(r'^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z]{1}[1-9A-Z]{1}Z[0-9A-Z]{1}$')

SCHEMA = '''
PRAGMA foreign_keys=ON;
CREATE TABLE IF NOT EXISTS users(
    id INTEGER PRIMARY KEY,
    username TEXT UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,
    full_name TEXT NOT NULL,
    role TEXT NOT NULL,
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS customers(
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    state TEXT NOT NULL,
    gstin TEXT DEFAULT '',
    kind TEXT DEFAULT 'Retailer',
    phone TEXT DEFAULT '',
    email TEXT DEFAULT '',
    address TEXT DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS products(
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    pack_size TEXT NOT NULL,
    selling_price_paise INTEGER NOT NULL,
    gst_rate TEXT NOT NULL DEFAULT '5',
    hsn_code TEXT NOT NULL DEFAULT '2106',
    batch_size INTEGER NOT NULL DEFAULT 200,
    reorder_level INTEGER NOT NULL DEFAULT 50
);
CREATE TABLE IF NOT EXISTS materials(
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    unit TEXT NOT NULL,
    rate_paise INTEGER NOT NULL,
    opening_qty TEXT NOT NULL,
    category TEXT NOT NULL,
    reorder_level TEXT NOT NULL DEFAULT '10'
);
CREATE TABLE IF NOT EXISTS bom_items(
    id INTEGER PRIMARY KEY,
    product_id INTEGER NOT NULL REFERENCES products(id),
    material_id INTEGER NOT NULL REFERENCES materials(id),
    qty TEXT NOT NULL,
    unit TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS suppliers(
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    contact_person TEXT DEFAULT '',
    phone TEXT DEFAULT '',
    email TEXT DEFAULT '',
    state TEXT NOT NULL DEFAULT 'Tamil Nadu',
    gstin TEXT DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS purchase_orders(
    id INTEGER PRIMARY KEY,
    po_no TEXT UNIQUE NOT NULL,
    supplier_id INTEGER NOT NULL REFERENCES suppliers(id),
    material_id INTEGER NOT NULL REFERENCES materials(id),
    ordered_qty TEXT NOT NULL,
    expected_rate_paise INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'Ordered',
    expected_date TEXT DEFAULT '',
    note TEXT DEFAULT '',
    created_by INTEGER REFERENCES users(id),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    received_at TEXT
);
CREATE TABLE IF NOT EXISTS purchases(
    id INTEGER PRIMARY KEY,
    material_id INTEGER NOT NULL REFERENCES materials(id),
    qty TEXT NOT NULL,
    rate_paise INTEGER NOT NULL,
    supplier_id INTEGER REFERENCES suppliers(id),
    purchase_order_id INTEGER REFERENCES purchase_orders(id),
    note TEXT DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS stock_ledger(
    id INTEGER PRIMARY KEY,
    material_id INTEGER REFERENCES materials(id),
    product_id INTEGER REFERENCES products(id),
    movement_type TEXT NOT NULL,
    qty TEXT NOT NULL,
    source_type TEXT NOT NULL,
    source_id TEXT NOT NULL,
    note TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS orders(
    id INTEGER PRIMARY KEY,
    customer_id INTEGER NOT NULL REFERENCES customers(id),
    salesman_id INTEGER NOT NULL REFERENCES users(id),
    status TEXT NOT NULL DEFAULT 'Submitted',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT,
    note TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS order_items(
    id INTEGER PRIMARY KEY,
    order_id INTEGER NOT NULL REFERENCES orders(id),
    product_id INTEGER NOT NULL REFERENCES products(id),
    qty INTEGER NOT NULL,
    unit_price_paise INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS invoices(
    id INTEGER PRIMARY KEY,
    order_id INTEGER UNIQUE NOT NULL REFERENCES orders(id),
    invoice_no TEXT UNIQUE NOT NULL,
    taxable_paise INTEGER NOT NULL,
    cgst_paise INTEGER NOT NULL,
    sgst_paise INTEGER NOT NULL,
    igst_paise INTEGER NOT NULL,
    total_paise INTEGER NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS dispatches(
    id INTEGER PRIMARY KEY,
    order_id INTEGER NOT NULL REFERENCES orders(id),
    product_id INTEGER NOT NULL REFERENCES products(id),
    qty INTEGER NOT NULL,
    note TEXT DEFAULT '',
    created_by INTEGER REFERENCES users(id),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS payments(
    id INTEGER PRIMARY KEY,
    customer_id INTEGER NOT NULL REFERENCES customers(id),
    invoice_id INTEGER NOT NULL REFERENCES invoices(id),
    amount_paise INTEGER NOT NULL,
    mode TEXT NOT NULL DEFAULT 'Bank Transfer',
    reference_no TEXT DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    note TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS production_runs(
    id INTEGER PRIMARY KEY,
    product_id INTEGER NOT NULL REFERENCES products(id),
    batch_no TEXT DEFAULT '',
    status TEXT NOT NULL DEFAULT 'Completed',
    expected_output INTEGER NOT NULL,
    actual_output INTEGER NOT NULL DEFAULT 0,
    damaged_pouches INTEGER NOT NULL DEFAULT 0,
    cartons_used INTEGER NOT NULL DEFAULT 0,
    labour_paise INTEGER NOT NULL DEFAULT 0,
    utilities_paise INTEGER NOT NULL DEFAULT 0,
    planned_date TEXT DEFAULT '',
    note TEXT DEFAULT '',
    created_by INTEGER REFERENCES users(id),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    completed_at TEXT
);
CREATE TABLE IF NOT EXISTS production_issues(
    id INTEGER PRIMARY KEY,
    run_id INTEGER NOT NULL REFERENCES production_runs(id),
    material_id INTEGER NOT NULL REFERENCES materials(id),
    actual_qty TEXT NOT NULL,
    standard_qty TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS audit_log(
    id INTEGER PRIMARY KEY,
    user_id INTEGER REFERENCES users(id),
    action TEXT NOT NULL,
    entity TEXT NOT NULL,
    entity_id TEXT,
    details TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
'''


def db():
    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    conn.execute('PRAGMA foreign_keys=ON')
    return conn


def _ensure_column(conn, table, column, definition):
    cols = {row['name'] for row in conn.execute(f'PRAGMA table_info({table})').fetchall()}
    if column not in cols:
        conn.execute(f'ALTER TABLE {table} ADD COLUMN {column} {definition}')


def _migrate_schema(conn):
    _ensure_column(conn, 'users', 'is_active', 'INTEGER NOT NULL DEFAULT 1')
    _ensure_column(conn, 'users', 'created_at', "TEXT NOT NULL DEFAULT ''")
    _ensure_column(conn, 'customers', 'phone', "TEXT DEFAULT ''")
    _ensure_column(conn, 'customers', 'email', "TEXT DEFAULT ''")
    _ensure_column(conn, 'customers', 'address', "TEXT DEFAULT ''")
    _ensure_column(conn, 'customers', 'created_at', "TEXT NOT NULL DEFAULT ''")
    _ensure_column(conn, 'products', 'hsn_code', "TEXT NOT NULL DEFAULT '2106'")
    _ensure_column(conn, 'products', 'batch_size', 'INTEGER NOT NULL DEFAULT 200')
    _ensure_column(conn, 'products', 'reorder_level', 'INTEGER NOT NULL DEFAULT 50')
    _ensure_column(conn, 'materials', 'reorder_level', "TEXT NOT NULL DEFAULT '10'")
    _ensure_column(conn, 'purchases', 'supplier_id', 'INTEGER')
    _ensure_column(conn, 'purchases', 'purchase_order_id', 'INTEGER')
    _ensure_column(conn, 'purchases', 'note', "TEXT DEFAULT ''")
    _ensure_column(conn, 'orders', 'updated_at', 'TEXT')
    _ensure_column(conn, 'dispatches', 'note', "TEXT DEFAULT ''")
    _ensure_column(conn, 'dispatches', 'created_by', 'INTEGER')
    _ensure_column(conn, 'payments', 'mode', "TEXT NOT NULL DEFAULT 'Bank Transfer'")
    _ensure_column(conn, 'payments', 'reference_no', "TEXT DEFAULT ''")
    _ensure_column(conn, 'production_runs', 'batch_no', "TEXT DEFAULT ''")
    _ensure_column(conn, 'production_runs', 'status', "TEXT NOT NULL DEFAULT 'Completed'")
    _ensure_column(conn, 'production_runs', 'planned_date', "TEXT DEFAULT ''")
    _ensure_column(conn, 'production_runs', 'note', "TEXT DEFAULT ''")
    _ensure_column(conn, 'production_runs', 'created_by', 'INTEGER')
    _ensure_column(conn, 'production_runs', 'completed_at', 'TEXT')


def init_db():
    conn = db()
    conn.executescript(SCHEMA)
    _migrate_schema(conn)
    if conn.execute('SELECT COUNT(*) n FROM users').fetchone()['n'] == 0:
        users = [
            ('owner', 'owner123', 'Factory Owner', 'Owner'),
            ('admin', 'admin123', 'Factory Admin', 'Admin'),
            ('salesA', 'sales123', 'Salesman A', 'Sales'),
            ('salesB', 'sales123', 'Salesman B', 'Sales'),
            ('production', 'prod123', 'Production Supervisor', 'Production'),
            ('auditor', 'audit123', 'External Auditor', 'Auditor'),
        ] if SEED_DEMO_DATA else []
        if not SEED_DEMO_DATA:
            owner_name = os.environ.get('INITIAL_OWNER_USERNAME', '').strip()
            owner_password = os.environ.get('INITIAL_OWNER_PASSWORD', '')
            if not owner_name or len(owner_password) < 12:
                conn.close()
                raise RuntimeError(
                    'Set INITIAL_OWNER_USERNAME and an INITIAL_OWNER_PASSWORD of at least 12 characters before first startup when demo seeding is disabled.'
                )
            users = [(owner_name, owner_password, 'Factory Owner', 'Owner')]
        conn.executemany(
            'INSERT INTO users(username,password_hash,full_name,role) VALUES(?,?,?,?)',
            [(u, generate_password_hash(p), n, r) for u, p, n, r in users],
        )
    if SEED_DEMO_DATA and conn.execute('SELECT COUNT(*) n FROM products').fetchone()['n'] == 0:
        conn.executemany(
            'INSERT INTO customers(name,state,gstin,kind,phone,email,address) VALUES(?,?,?,?,?,?,?)',
            [
                ('Retailer A', 'Tamil Nadu', '33AAAAA0000A1Z5', 'Retailer', '9876543210', 'retailera@example.com', 'Chennai, Tamil Nadu'),
                ('Distributor B', 'Karnataka', '29BBBBB0000B1Z4', 'Distributor', '9876501234', 'distb@example.com', 'Bengaluru, Karnataka'),
            ],
        )
        conn.executemany(
            'INSERT INTO suppliers(name,contact_person,phone,email,state,gstin) VALUES(?,?,?,?,?,?)',
            [
                ('Kaveri Agro Mills', 'R. Sundaram', '9443123456', 'orders@kaverimills.example', 'Tamil Nadu', '33AABCK1234A1Z2'),
                ('Southern Oils & Pack', 'M. Karthik', '9442987654', 'supply@southernoils.example', 'Tamil Nadu', '33AABCS5678B1Z9'),
            ],
        )
        conn.execute(
            "INSERT INTO products(name,pack_size,selling_price_paise,gst_rate,hsn_code,batch_size,reorder_level) VALUES('Murukku','200 g',5000,'5','2106',200,50)"
        )
        mats = [
            ('Flour', 'kg', 4200, '100', 'Raw', '30'),
            ('Cooking oil', 'litre', 14000, '30', 'Raw', '15'),
            ('Salt and spice mix', 'kg', 20000, '5', 'Raw', '2'),
            ('200 g pouch', 'piece', 250, '500', 'Packaging', '150'),
            ('Carton', 'piece', 1500, '30', 'Packaging', '10'),
        ]
        conn.executemany(
            'INSERT INTO materials(name,unit,rate_paise,opening_qty,category,reorder_level) VALUES(?,?,?,?,?,?)',
            mats,
        )
        for row in conn.execute('SELECT id, opening_qty FROM materials ORDER BY id').fetchall():
            conn.execute(
                "INSERT INTO stock_ledger(material_id,movement_type,qty,source_type,source_id,note) VALUES(?,'OPENING',?,'Seed','OPENING','Opening balance')",
                (row['id'], row['opening_qty']),
            )
        conn.execute(
            "INSERT INTO stock_ledger(product_id,movement_type,qty,source_type,source_id,note) VALUES(1,'OPENING','50','Seed','OPENING','Opening finished goods')"
        )
        mat_map = {r['name']: r['id'] for r in conn.execute('SELECT id, name FROM materials').fetchall()}
        bom_seed = [
            (1, mat_map['Flour'], '40', 'kg'),
            (1, mat_map['Cooking oil'], '10', 'litre'),
            (1, mat_map['Salt and spice mix'], '1.2', 'kg'),
            (1, mat_map['200 g pouch'], '200', 'piece'),
            (1, mat_map['Carton'], '10', 'piece'),
        ]
        conn.executemany('INSERT INTO bom_items(product_id,material_id,qty,unit) VALUES(?,?,?,?)', bom_seed)
    conn.commit()
    conn.close()


def money(paise):
    return '₹{:,.2f}'.format((paise or 0) / 100)


def dec(v):
    try:
        return Decimal(str(v).strip())
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise ValueError('Enter a valid numeric value.') from exc


def flash_operation_error(exc):
    if isinstance(exc, ValueError):
        message = str(exc)
    else:
        app.logger.exception('Business operation failed')
        message = 'This operation could not be completed. No changes were saved; please retry or contact the administrator.'
    flash(message, 'error')


def fmt(v):
    d = dec(v).quantize(Decimal('0.001'), rounding=ROUND_HALF_UP)
    text = format(d, 'f')
    return text.rstrip('0').rstrip('.') if '.' in text else text


def parse_rupees_to_paise(value, allow_zero=True):
    amount = dec(value)
    if amount < 0 or (not allow_zero and amount <= 0):
        raise ValueError('Amount must be positive.' if not allow_zero else 'Amount cannot be negative.')
    return int((amount * Decimal('100')).quantize(Decimal('1'), rounding=ROUND_HALF_UP))


def generate_csrf_token():
    if '_csrf_token' not in session:
        session['_csrf_token'] = secrets.token_hex(32)
    return session['_csrf_token']


app.jinja_env.globals['csrf_token'] = generate_csrf_token


@app.before_request
def csrf_protect():
    if request.method in ('POST', 'PUT', 'PATCH', 'DELETE'):
        token = session.get('_csrf_token')
        submitted = request.form.get('csrf_token') or request.headers.get('X-CSRFToken')
        if not token or not submitted or not hmac.compare_digest(str(token), str(submitted)):
            return render_template('error.html', code=400, title='Security Check Failed', message='Your form session token is missing or expired. Please go back, refresh the page, and try again.'), 400


def log(conn, action, entity, eid='', details=''):
    conn.execute(
        'INSERT INTO audit_log(user_id,action,entity,entity_id,details) VALUES(?,?,?,?,?)',
        (session.get('uid'), action, entity, str(eid), details),
    )


def role_matches(user_role, allowed):
    if user_role in allowed:
        return True
    if user_role in SALES_ROLES and any(r in SALES_ROLES for r in allowed):
        return True
    return False


def is_sales_role(user_role):
    return user_role in SALES_ROLES


def login_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not session.get('uid'):
            return redirect(url_for('login'))
        return fn(*args, **kwargs)

    return wrapper


def roles(*allowed):
    def deco(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            if not role_matches(session.get('role'), allowed):
                flash('You do not have permission to access that section.', 'error')
                return redirect(url_for('dashboard'))
            return fn(*args, **kwargs)

        return wrapper

    return deco


def qty_balance(conn, material_id=None, product_id=None):
    if material_id is not None:
        rows = conn.execute('SELECT movement_type, qty FROM stock_ledger WHERE material_id=?', (material_id,)).fetchall()
    else:
        rows = conn.execute('SELECT movement_type, qty FROM stock_ledger WHERE product_id=?', (product_id,)).fetchall()
    total = Decimal('0')
    for r in rows:
        q = dec(r['qty'])
        total += q if r['movement_type'] in ('OPENING', 'RECEIPT', 'PRODUCTION_IN', 'ADJUST_IN') else -q
    return total


def material_stock_list(conn):
    mats = conn.execute('SELECT * FROM materials ORDER BY category, name').fetchall()
    result = []
    for m in mats:
        bal = qty_balance(conn, material_id=m['id'])
        reorder = dec(m['reorder_level'] or '0')
        result.append(
            {
                'id': m['id'],
                'name': m['name'],
                'unit': m['unit'],
                'category': m['category'],
                'rate_paise': m['rate_paise'],
                'qty': fmt(bal),
                'qty_dec': bal,
                'reorder_level': fmt(reorder),
                'low_stock': bal <= reorder,
                'value_paise': int((bal * Decimal(m['rate_paise'])).quantize(Decimal('1'), rounding=ROUND_HALF_UP)),
            }
        )
    return result


def product_stock_list(conn):
    prods = conn.execute('SELECT * FROM products ORDER BY id').fetchall()
    result = []
    for p in prods:
        bal = qty_balance(conn, product_id=p['id'])
        reorder = Decimal(str(p['reorder_level'] or 0))
        result.append(
            {
                'id': p['id'],
                'name': p['name'],
                'pack_size': p['pack_size'],
                'selling_price_paise': p['selling_price_paise'],
                'gst_rate': p['gst_rate'],
                'hsn_code': p['hsn_code'],
                'batch_size': p['batch_size'],
                'qty': int(bal),
                'reorder_level': int(reorder),
                'low_stock': bal <= reorder,
            }
        )
    return result


def compute_run_metrics(conn, run):
    issues = conn.execute(
        'SELECT pi.*, m.name, m.unit, m.rate_paise FROM production_issues pi JOIN materials m ON m.id=pi.material_id WHERE pi.run_id=? ORDER BY pi.id',
        (run['id'],),
    ).fetchall()
    material_cost = Decimal('0')
    variance_items = []
    max_abs_var = Decimal('0')
    max_var_signed = Decimal('0')
    max_var_name = ''
    for x in issues:
        aq = dec(x['actual_qty'])
        sq = dec(x['standard_qty'])
        material_cost += aq * Decimal(x['rate_paise'])
        pct = ((aq - sq) / sq * Decimal('100')) if sq > 0 else Decimal('0')
        if abs(pct) >= max_abs_var:
            max_abs_var = abs(pct)
            max_var_signed = pct
            max_var_name = x['name']
        variance_items.append(f"{x['name']}: {pct:+.1f}%")
    total_cost = material_cost + Decimal(run['labour_paise'] or 0) + Decimal(run['utilities_paise'] or 0)
    yield_var = (
        (Decimal(run['actual_output']) - Decimal(run['expected_output'])) / Decimal(run['expected_output']) * Decimal('100')
        if run['expected_output'] > 0 and run['status'] == 'Completed'
        else Decimal('0')
    )
    cost_per_packet = float(total_cost / Decimal(max(run['actual_output'], 1)) / Decimal('100')) if run['status'] == 'Completed' and run['actual_output'] > 0 else 0.0
    return dict(run) | {
        'yield_variance': float(yield_var),
        'max_mat_variance': float(max_var_signed),
        'max_mat_name': max_var_name,
        'max_abs_mat_variance': float(max_abs_var),
        'total_cost_paise': int(total_cost.quantize(Decimal('1'), rounding=ROUND_HALF_UP)),
        'cost_per_packet': cost_per_packet,
        'variance_summary': ', '.join(variance_items) if variance_items else 'Awaiting completion',
    }


def next_document_number(conn, table, col, prefix):
    fy = datetime.now().year if datetime.now().month >= 4 else datetime.now().year - 1
    fy_prefix = f'{prefix}{fy}-{str(fy + 1)[-2:]}/'
    rows = conn.execute(f'SELECT {col} FROM {table} WHERE {col} LIKE ?', (fy_prefix + '%',)).fetchall()
    max_seq = 0
    for r in rows:
        try:
            max_seq = max(max_seq, int(r[col].split('/')[-1]))
        except (ValueError, IndexError):
            pass
    return f'{fy_prefix}{max_seq + 1:04d}'


def dashboard_data(conn):
    sales = conn.execute('SELECT COALESCE(SUM(total_paise),0) v FROM invoices').fetchone()['v']
    collected = conn.execute('SELECT COALESCE(SUM(amount_paise),0) v FROM payments').fetchone()['v']
    outstanding = max(sales - collected, 0)
    pending_invoices = conn.execute(
        '''
        SELECT COUNT(*) n FROM (
            SELECT i.id, i.total_paise - COALESCE((SELECT SUM(p.amount_paise) FROM payments p WHERE p.invoice_id=i.id), 0) AS bal
            FROM invoices i
        ) WHERE bal > 0
        '''
    ).fetchone()['n']
    prods = product_stock_list(conn)
    mats = material_stock_list(conn)
    low_stock_count = sum(1 for m in mats if m['low_stock']) + sum(1 for p in prods if p['low_stock'])
    total_finished = sum(p['qty'] for p in prods)
    completed_runs = conn.execute("SELECT COALESCE(SUM(actual_output),0) total_out, COUNT(*) cnt FROM production_runs WHERE status='Completed'").fetchone()
    planned_runs = conn.execute("SELECT COUNT(*) cnt FROM production_runs WHERE status IN ('Planned','In Progress')").fetchone()['cnt']
    return {
        'orders': conn.execute('SELECT COUNT(*) n FROM orders').fetchone()['n'],
        'pending': conn.execute("SELECT COUNT(*) n FROM orders WHERE status IN ('Submitted','Approved','Partially Dispatched')").fetchone()['n'],
        'sales': money(sales),
        'collected': money(collected),
        'outstanding': money(outstanding),
        'pending_invoices': pending_invoices,
        'finished': total_finished,
        'primary_product': f"{prods[0]['name']} {prods[0]['pack_size']}" if prods else 'Finished goods',
        'low_stock_count': low_stock_count,
        'completed_runs': completed_runs['cnt'],
        'total_produced': completed_runs['total_out'],
        'active_plans': planned_runs,
    }


def _amount_in_words(amount_paise):
    rupees = amount_paise // 100
    paise = amount_paise % 100
    ones = [
        '', 'One', 'Two', 'Three', 'Four', 'Five', 'Six', 'Seven', 'Eight', 'Nine',
        'Ten', 'Eleven', 'Twelve', 'Thirteen', 'Fourteen', 'Fifteen', 'Sixteen',
        'Seventeen', 'Eighteen', 'Nineteen',
    ]
    tens = ['', '', 'Twenty', 'Thirty', 'Forty', 'Fifty', 'Sixty', 'Seventy', 'Eighty', 'Ninety']

    def two_digits(n):
        if n < 20:
            return ones[n]
        return tens[n // 10] + ((' ' + ones[n % 10]) if n % 10 else '')

    def three_digits(n):
        if n < 100:
            return two_digits(n)
        rem = n % 100
        return ones[n // 100] + ' Hundred' + ((' ' + two_digits(rem)) if rem else '')

    def indian_words(n):
        if n == 0:
            return 'Zero'
        parts = []
        crore = n // 10000000
        n %= 10000000
        lakh = n // 100000
        n %= 100000
        thousand = n // 1000
        n %= 1000
        if crore:
            parts.append(indian_words(crore) + ' Crore')
        if lakh:
            parts.append(two_digits(lakh) + ' Lakh')
        if thousand:
            parts.append(two_digits(thousand) + ' Thousand')
        if n:
            parts.append(three_digits(n))
        return ' '.join(parts)

    text = f'INR {indian_words(rupees)}'
    if paise:
        text += f' and {two_digits(paise)} Paise'
    return text + ' Only'


init_db()


@app.route('/')
def home():
    return redirect(url_for('dashboard') if session.get('uid') else url_for('login'))


@app.route('/login', methods=['GET', 'POST'])
def login():
    if session.get('uid'):
        return redirect(url_for('dashboard'))
    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        password = request.form.get('password', '')
        conn = db()
        user = conn.execute('SELECT * FROM users WHERE username=?', (username,)).fetchone()
        if user and user['is_active'] and check_password_hash(user['password_hash'], password):
            session.clear()
            session.update(
                uid=user['id'],
                username=user['username'],
                name=user['full_name'],
                role=user['role'],
            )
            generate_csrf_token()
            log(conn, 'Signed in', 'User', user['id'], f'Role: {user["role"]}')
            conn.commit()
            conn.close()
            return redirect(url_for('dashboard'))
        conn.close()
        flash('Invalid username, password, or inactive account.', 'error')
    return render_template('login.html', seed_demo=SEED_DEMO_DATA)


@app.route('/logout', methods=['POST'])
def logout():
    if session.get('uid'):
        conn = db()
        log(conn, 'Signed out', 'User', session.get('uid'), session.get('username', ''))
        conn.commit()
        conn.close()
    session.clear()
    return redirect(url_for('login'))


@app.route('/dashboard')
@login_required
def dashboard():
    conn = db()
    stats = dashboard_data(conn)
    inventory_list = material_stock_list(conn)
    product_list = product_stock_list(conn)
    order_sql = '''
        SELECT o.id, o.status, o.created_at, cu.name customer, u.full_name salesman,
               COALESCE((SELECT SUM(qty) FROM order_items WHERE order_id=o.id), 0) qty
        FROM orders o
        JOIN customers cu ON cu.id=o.customer_id
        JOIN users u ON u.id=o.salesman_id
    '''
    if is_sales_role(session['role']):
        recent = conn.execute(order_sql + ' WHERE o.salesman_id=? ORDER BY o.id DESC LIMIT 6', (session['uid'],)).fetchall()
    else:
        recent = conn.execute(order_sql + ' ORDER BY o.id DESC LIMIT 6').fetchall()
    runs_raw = conn.execute(
        'SELECT r.*, p.name product_name, p.pack_size FROM production_runs r JOIN products p ON p.id=r.product_id ORDER BY r.id DESC LIMIT 5'
    ).fetchall()
    runs = [compute_run_metrics(conn, r) for r in runs_raw]
    unpaid_invoices = conn.execute(
        '''
        SELECT i.id, i.invoice_no, i.total_paise, cu.name customer,
               COALESCE((SELECT SUM(p.amount_paise) FROM payments p WHERE p.invoice_id=i.id), 0) paid_paise
        FROM invoices i
        JOIN orders o ON o.id=i.order_id
        JOIN customers cu ON cu.id=o.customer_id
        ORDER BY i.id DESC LIMIT 5
        '''
    ).fetchall()
    conn.close()
    return render_template(
        'dashboard.html',
        stats=stats,
        inventory=inventory_list,
        products=product_list,
        recent=recent,
        runs=runs,
        unpaid_invoices=[r for r in unpaid_invoices if r['total_paise'] > r['paid_paise']],
    )


@app.route('/customers')
@login_required
@roles('Sales', 'Admin', 'Owner', 'Auditor')
def customers():
    conn = db()
    rows = conn.execute(
        '''
        SELECT c.*,
               (SELECT COUNT(*) FROM orders o WHERE o.customer_id=c.id) order_count,
               COALESCE((SELECT SUM(i.total_paise) FROM invoices i JOIN orders o ON o.id=i.order_id WHERE o.customer_id=c.id), 0) invoiced_paise,
               COALESCE((SELECT SUM(p.amount_paise) FROM payments p WHERE p.customer_id=c.id), 0) paid_paise
        FROM customers c
        ORDER BY c.name
        '''
    ).fetchall()
    conn.close()
    return render_template('customers.html', customers=rows)


@app.route('/customers/create', methods=['POST'])
@login_required
@roles('Sales', 'Admin', 'Owner')
def create_customer():
    conn = db()
    try:
        name = request.form.get('name', '').strip()
        state = request.form.get('state', '').strip()
        gstin = request.form.get('gstin', '').strip().upper()
        kind = request.form.get('kind', 'Retailer').strip() or 'Retailer'
        phone = request.form.get('phone', '').strip()
        email = request.form.get('email', '').strip()
        address = request.form.get('address', '').strip()
        if not name or not state:
            raise ValueError('Customer name and state are required.')
        if gstin and not GSTIN_RE.match(gstin):
            raise ValueError('GSTIN must be a valid 15-character format (e.g., 33AAAAA0000A1Z5).')
        cur = conn.execute(
            'INSERT INTO customers(name,state,gstin,kind,phone,email,address) VALUES(?,?,?,?,?,?,?)',
            (name, state, gstin, kind, phone, email, address),
        )
        log(conn, 'Created', 'Customer', cur.lastrowid, f'{name} ({state})')
        conn.commit()
        flash(f'Customer {name} added.', 'success')
    except Exception as exc:
        conn.rollback()
        flash_operation_error(exc)
    conn.close()
    return redirect(url_for('customers'))


@app.route('/customers/<int:cid>/edit', methods=['POST'])
@login_required
@roles('Sales', 'Admin', 'Owner')
def edit_customer(cid):
    conn = db()
    try:
        cust = conn.execute('SELECT * FROM customers WHERE id=?', (cid,)).fetchone()
        if not cust:
            raise ValueError('Customer not found.')
        name = request.form.get('name', '').strip()
        state = request.form.get('state', '').strip()
        gstin = request.form.get('gstin', '').strip().upper()
        kind = request.form.get('kind', 'Retailer').strip() or 'Retailer'
        phone = request.form.get('phone', '').strip()
        email = request.form.get('email', '').strip()
        address = request.form.get('address', '').strip()
        if not name or not state:
            raise ValueError('Customer name and state are required.')
        if gstin and not GSTIN_RE.match(gstin):
            raise ValueError('GSTIN must be a valid 15-character format.')
        conn.execute(
            'UPDATE customers SET name=?, state=?, gstin=?, kind=?, phone=?, email=?, address=? WHERE id=?',
            (name, state, gstin, kind, phone, email, address, cid),
        )
        log(conn, 'Updated', 'Customer', cid, f'{name} ({state})')
        conn.commit()
        flash(f'Customer {name} updated.', 'success')
    except Exception as exc:
        conn.rollback()
        flash_operation_error(exc)
    conn.close()
    return redirect(url_for('customers'))


@app.route('/orders')
@login_required
def orders():
    conn = db()
    status_filter = request.args.get('status', '').strip()
    search_q = request.args.get('q', '').strip()
    query = '''
        SELECT o.*, cu.name customer, cu.state customer_state, u.full_name salesman,
               oi.product_id, oi.qty, oi.unit_price_paise,
               p.name product_name, p.pack_size,
               i.id invoice_id, i.invoice_no,
               COALESCE((SELECT SUM(d.qty) FROM dispatches d WHERE d.order_id=o.id), 0) dispatched_qty
        FROM orders o
        JOIN customers cu ON cu.id=o.customer_id
        JOIN users u ON u.id=o.salesman_id
        LEFT JOIN order_items oi ON oi.order_id=o.id
        LEFT JOIN products p ON p.id=oi.product_id
        LEFT JOIN invoices i ON i.order_id=o.id
        WHERE 1=1
    '''
    params = []
    if is_sales_role(session['role']):
        query += ' AND o.salesman_id=?'
        params.append(session['uid'])
    if status_filter:
        query += ' AND o.status=?'
        params.append(status_filter)
    if search_q:
        query += ' AND (cu.name LIKE ? OR u.full_name LIKE ? OR CAST(o.id AS TEXT)=?)'
        like = f'%{search_q}%'
        params.extend([like, like, search_q.lstrip('#')])
    rows = conn.execute(query + ' ORDER BY o.id DESC', params).fetchall()
    customers_list = conn.execute('SELECT * FROM customers ORDER BY name').fetchall()
    products_list = product_stock_list(conn)
    conn.close()
    return render_template(
        'orders.html',
        orders=rows,
        customers=customers_list,
        products=products_list,
        status_filter=status_filter,
        search_q=search_q,
    )


@app.route('/orders/create', methods=['POST'])
@login_required
@roles('Sales', 'Admin', 'Owner')
def create_order():
    conn = db()
    try:
        customer_id = int(request.form['customer_id'])
        product_id = int(request.form['product_id'])
        qty = int(request.form['qty'])
        note = request.form.get('note', '').strip()
        if qty < 1:
            raise ValueError('Quantity must be at least 1.')
        cust = conn.execute('SELECT id, name FROM customers WHERE id=?', (customer_id,)).fetchone()
        prod = conn.execute('SELECT id, name, selling_price_paise FROM products WHERE id=?', (product_id,)).fetchone()
        if not cust or not prod:
            raise ValueError('Select a valid customer and product.')
        cur = conn.execute(
            "INSERT INTO orders(customer_id,salesman_id,status,note) VALUES(?,?,'Submitted',?)",
            (customer_id, session['uid'], note),
        )
        oid = cur.lastrowid
        conn.execute(
            'INSERT INTO order_items(order_id,product_id,qty,unit_price_paise) VALUES(?,?,?,?)',
            (oid, product_id, qty, prod['selling_price_paise']),
        )
        log(conn, 'Created', 'Order', oid, f'{cust["name"]} · {prod["name"]} × {qty}')
        conn.commit()
        flash('Order submitted to factory admin.', 'success')
    except Exception as exc:
        conn.rollback()
        flash_operation_error(exc)
    conn.close()
    return redirect(url_for('orders'))


@app.route('/orders/<int:oid>/edit', methods=['GET', 'POST'])
@login_required
@roles('Sales', 'Admin', 'Owner')
def edit_order(oid):
    conn = db()
    try:
        order = conn.execute('SELECT * FROM orders WHERE id=?', (oid,)).fetchone()
        item = conn.execute('SELECT * FROM order_items WHERE order_id=?', (oid,)).fetchone()
        if not order or not item:
            raise ValueError('Order not found.')
        if is_sales_role(session['role']) and order['salesman_id'] != session['uid']:
            raise ValueError('You can only edit your own submitted orders.')
        if order['status'] != 'Submitted':
            raise ValueError('Only Submitted orders can be edited.')
        if request.method == 'GET':
            customers_list = conn.execute('SELECT * FROM customers ORDER BY name').fetchall()
            products_list = conn.execute('SELECT * FROM products ORDER BY name').fetchall()
            conn.close()
            return render_template(
                'order_edit.html', order=order, item=item,
                customers=customers_list, products=products_list,
            )
        customer_id = int(request.form['customer_id'])
        product_id = int(request.form['product_id'])
        qty = int(request.form['qty'])
        note = request.form.get('note', '').strip()
        if qty < 1:
            raise ValueError('Quantity must be at least 1.')
        cust = conn.execute('SELECT id FROM customers WHERE id=?', (customer_id,)).fetchone()
        prod = conn.execute('SELECT id, selling_price_paise FROM products WHERE id=?', (product_id,)).fetchone()
        if not cust or not prod:
            raise ValueError('Select a valid customer and product.')
        unit_price = prod['selling_price_paise']
        if request.form.get('unit_price_rupees') and role_matches(session['role'], ('Admin', 'Owner')):
            unit_price = parse_rupees_to_paise(request.form['unit_price_rupees'], allow_zero=False)
        conn.execute(
            'UPDATE orders SET customer_id=?, note=?, updated_at=CURRENT_TIMESTAMP WHERE id=?',
            (customer_id, note, oid),
        )
        conn.execute(
            'UPDATE order_items SET product_id=?, qty=?, unit_price_paise=? WHERE order_id=?',
            (product_id, qty, unit_price, oid),
        )
        log(conn, 'Updated', 'Order', oid, f'Product #{product_id} · Qty {qty}')
        conn.commit()
        flash(f'Order #{oid} updated.', 'success')
    except Exception as exc:
        conn.rollback()
        flash_operation_error(exc)
    conn.close()
    return redirect(url_for('orders'))


@app.route('/orders/<int:oid>/approve', methods=['POST'])
@login_required
@roles('Admin', 'Owner')
def approve_order(oid):
    conn = db()
    try:
        order = conn.execute('SELECT * FROM orders WHERE id=?', (oid,)).fetchone()
        item = conn.execute('SELECT * FROM order_items WHERE order_id=?', (oid,)).fetchone()
        if not order or not item:
            raise ValueError('Order not found.')
        if order['status'] != 'Submitted':
            raise ValueError(f'Order #{oid} cannot be approved because its status is {order["status"]}.')
        existing_inv = conn.execute('SELECT invoice_no FROM invoices WHERE order_id=?', (oid,)).fetchone()
        if existing_inv:
            raise ValueError(f'Duplicate approval blocked: invoice {existing_inv["invoice_no"]} already exists.')
        available = qty_balance(conn, product_id=item['product_id'])
        if available < item['qty']:
            short = item['qty'] - int(available)
            raise ValueError(f'Insufficient finished stock: {short} packets short. Produce stock before approving.')
        price = item['unit_price_paise']
        if request.form.get('unit_price_rupees'):
            price = parse_rupees_to_paise(request.form['unit_price_rupees'], allow_zero=False)
        taxable = price * item['qty']
        product = conn.execute('SELECT gst_rate FROM products WHERE id=?', (item['product_id'],)).fetchone()
        gst_pct = dec(product['gst_rate'] or '5') / Decimal('100')
        customer = conn.execute('SELECT state FROM customers WHERE id=?', (order['customer_id'],)).fetchone()
        cgst = sgst = igst = 0
        if customer['state'].strip().lower() == FACTORY_STATE.strip().lower():
            cgst = int((Decimal(taxable) * gst_pct / Decimal('2')).quantize(Decimal('1'), rounding=ROUND_HALF_UP))
            sgst = cgst
        else:
            igst = int((Decimal(taxable) * gst_pct).quantize(Decimal('1'), rounding=ROUND_HALF_UP))
        total = taxable + cgst + sgst + igst
        inv_no = next_document_number(conn, 'invoices', 'invoice_no', '')
        conn.execute('UPDATE order_items SET unit_price_paise=? WHERE order_id=?', (price, oid))
        conn.execute(
            'INSERT INTO invoices(order_id,invoice_no,taxable_paise,cgst_paise,sgst_paise,igst_paise,total_paise) VALUES(?,?,?,?,?,?,?)',
            (oid, inv_no, taxable, cgst, sgst, igst, total),
        )
        conn.execute("UPDATE orders SET status='Approved', updated_at=CURRENT_TIMESTAMP WHERE id=?", (oid,))
        log(conn, 'Approved and invoiced', 'Order', oid, inv_no)
        conn.commit()
        flash(f'Order approved. Invoice {inv_no} generated. Dispatch it from the invoice page.', 'success')
        conn.close()
        return redirect(url_for('invoices'))
    except Exception as exc:
        conn.rollback()
        flash_operation_error(exc)
        conn.close()
        return redirect(url_for('orders'))


@app.route('/orders/<int:oid>/reject', methods=['POST'])
@login_required
@roles('Admin', 'Owner')
def reject_order(oid):
    conn = db()
    try:
        order = conn.execute('SELECT * FROM orders WHERE id=?', (oid,)).fetchone()
        if not order:
            raise ValueError('Order not found.')
        if order['status'] != 'Submitted':
            raise ValueError(f'Only Submitted orders can be rejected (current status: {order["status"]}).')
        conn.execute("UPDATE orders SET status='Rejected', updated_at=CURRENT_TIMESTAMP WHERE id=?", (oid,))
        log(conn, 'Rejected', 'Order', oid)
        conn.commit()
        flash(f'Order #{oid} rejected.', 'success')
    except Exception as exc:
        conn.rollback()
        flash_operation_error(exc)
    conn.close()
    return redirect(url_for('orders'))


@app.route('/production')
@login_required
@roles('Production', 'Admin', 'Owner', 'Auditor')
def production():
    conn = db()
    products_list = conn.execute('SELECT * FROM products ORDER BY id').fetchall()
    selected_pid = request.args.get('product_id', type=int) or (products_list[0]['id'] if products_list else 1)
    selected_product = conn.execute('SELECT * FROM products WHERE id=?', (selected_pid,)).fetchone()
    if not selected_product and products_list:
        selected_product = products_list[0]
        selected_pid = selected_product['id']
    materials_list = conn.execute('SELECT * FROM materials ORDER BY id').fetchall()
    bom = conn.execute(
        'SELECT b.*, m.name, m.unit, m.category, m.rate_paise FROM bom_items b JOIN materials m ON m.id=b.material_id WHERE b.product_id=? ORDER BY b.id',
        (selected_pid,),
    ).fetchall()
    runs_raw = conn.execute(
        '''
        SELECT r.*, p.name product_name, p.pack_size, u.full_name creator_name
        FROM production_runs r
        JOIN products p ON p.id=r.product_id
        LEFT JOIN users u ON u.id=r.created_by
        ORDER BY r.id DESC
        '''
    ).fetchall()
    runs = [compute_run_metrics(conn, run) for run in runs_raw]
    stock = {m['id']: fmt(qty_balance(conn, material_id=m['id'])) for m in materials_list}
    stock_raw = {m['id']: float(qty_balance(conn, material_id=m['id'])) for m in materials_list}
    conn.close()
    return render_template(
        'production.html',
        products=products_list,
        selected_product=selected_product,
        materials=materials_list,
        bom=bom,
        runs=runs,
        stock=stock,
        stock_raw=stock_raw,
    )


def _execute_production_completion(conn, product, bom_rows, form_data, existing_run=None):
    expected = int(form_data.get('expected_output', product['batch_size']))
    actual = int(form_data['actual_output'])
    damaged = int(form_data.get('damaged_pouches', 0))
    cartons = int(form_data.get('cartons_used', 0))
    labour = parse_rupees_to_paise(form_data.get('labour', '0') or '0')
    utilities = parse_rupees_to_paise(form_data.get('utilities', '0') or '0')
    note = form_data.get('note', '').strip()
    if expected < 1 or actual < 0 or damaged < 0 or cartons < 0:
        raise ValueError('Output and count fields must be non-negative (expected output >= 1).')
    if not bom_rows:
        raise ValueError('No BOM items configured for this product. Add BOM items before recording production.')

    batch_size = Decimal(max(product['batch_size'] or 200, 1))
    scale = Decimal(expected) / batch_size
    issues = []
    for b in bom_rows:
        mid = b['material_id']
        field_key = f'material_{mid}'
        raw_val = form_data.get(field_key)
        if raw_val is None or str(raw_val).strip() == '':
            raise ValueError(f'Missing consumed quantity for {b["name"]}.')
        issued_qty = dec(raw_val)
        if issued_qty < 0:
            raise ValueError(f'Quantity for {b["name"]} cannot be negative.')
        available = qty_balance(conn, material_id=mid)
        if available < issued_qty:
            raise ValueError(f'Insufficient stock for {b["name"]}: available {fmt(available)} {b["unit"]}, needed {fmt(issued_qty)} {b["unit"]}.')
        std_qty = (dec(b['qty']) * scale).quantize(Decimal('0.001'), rounding=ROUND_HALF_UP)
        issues.append((mid, issued_qty, std_qty))

    if existing_run:
        rid = existing_run['id']
        conn.execute(
            '''
            UPDATE production_runs
            SET status='Completed', expected_output=?, actual_output=?, damaged_pouches=?, cartons_used=?,
                labour_paise=?, utilities_paise=?, note=?, completed_at=CURRENT_TIMESTAMP
            WHERE id=?
            ''',
            (expected, actual, damaged, cartons, labour, utilities, note or existing_run['note'], rid),
        )
    else:
        batch_no = form_data.get('batch_no', '').strip() or f'BATCH-{datetime.now().strftime("%Y%m%d-%H%M%S")}'
        cur = conn.execute(
            '''
            INSERT INTO production_runs(
                product_id, batch_no, status, expected_output, actual_output,
                damaged_pouches, cartons_used, labour_paise, utilities_paise,
                planned_date, note, created_by, completed_at
            )
            VALUES(?, ?, 'Completed', ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
            ''',
            (
                product['id'],
                batch_no,
                expected,
                actual,
                damaged,
                cartons,
                labour,
                utilities,
                datetime.now().strftime('%Y-%m-%d'),
                note,
                session.get('uid'),
            ),
        )
        rid = cur.lastrowid

    for mid, issued_qty, std_qty in issues:
        conn.execute(
            'INSERT INTO production_issues(run_id,material_id,actual_qty,standard_qty) VALUES(?,?,?,?)',
            (rid, mid, fmt(issued_qty), fmt(std_qty)),
        )
        conn.execute(
            "INSERT INTO stock_ledger(material_id,movement_type,qty,source_type,source_id,note) VALUES(?,'ISSUE',?,'ProductionRun',?,'Production consumption')",
            (mid, fmt(issued_qty), str(rid)),
        )
    if actual > 0:
        conn.execute(
            "INSERT INTO stock_ledger(product_id,movement_type,qty,source_type,source_id,note) VALUES(?,'PRODUCTION_IN',?,'ProductionRun',?,'Good packets produced')",
            (product['id'], str(actual), str(rid)),
        )
    log(conn, 'Completed production', 'ProductionRun', rid, f'{product["name"]}: actual {actual} / expected {expected}')
    return rid


@app.route('/production/plan', methods=['POST'])
@login_required
@roles('Production', 'Admin', 'Owner')
def plan_production():
    conn = db()
    try:
        product_id = int(request.form.get('product_id', 1))
        expected = int(request.form['expected_output'])
        planned_date = request.form.get('planned_date', '').strip() or datetime.now().strftime('%Y-%m-%d')
        note = request.form.get('note', '').strip()
        if expected < 1:
            raise ValueError('Planned output must be at least 1.')
        prod = conn.execute('SELECT * FROM products WHERE id=?', (product_id,)).fetchone()
        if not prod:
            raise ValueError('Product not found.')
        batch_no = request.form.get('batch_no', '').strip() or next_document_number(conn, 'production_runs', 'batch_no', 'PLAN-')
        cur = conn.execute(
            '''
            INSERT INTO production_runs(
                product_id, batch_no, status, expected_output, actual_output,
                damaged_pouches, cartons_used, labour_paise, utilities_paise,
                planned_date, note, created_by
            )
            VALUES(?, ?, 'Planned', ?, 0, 0, 0, 0, 0, ?, ?, ?)
            ''',
            (product_id, batch_no, expected, planned_date, note, session.get('uid')),
        )
        log(conn, 'Planned production', 'ProductionRun', cur.lastrowid, f'{batch_no}: {prod["name"]} × {expected}')
        conn.commit()
        flash(f'Production plan {batch_no} created for {expected} units.', 'success')
    except Exception as exc:
        conn.rollback()
        flash_operation_error(exc)
    conn.close()
    return redirect(url_for('production'))


@app.route('/production/<int:rid>/start', methods=['POST'])
@login_required
@roles('Production', 'Admin', 'Owner')
def start_production(rid):
    conn = db()
    try:
        run = conn.execute('SELECT * FROM production_runs WHERE id=?', (rid,)).fetchone()
        if not run:
            raise ValueError('Production run not found.')
        if run['status'] != 'Planned':
            raise ValueError('Only Planned runs can be started.')
        conn.execute("UPDATE production_runs SET status='In Progress' WHERE id=?", (rid,))
        log(conn, 'Started production', 'ProductionRun', rid, run['batch_no'])
        conn.commit()
        flash(f'Production run #{rid} marked In Progress.', 'success')
    except Exception as exc:
        conn.rollback()
        flash_operation_error(exc)
    conn.close()
    return redirect(url_for('production'))


@app.route('/production/<int:rid>/cancel', methods=['POST'])
@login_required
@roles('Production', 'Admin', 'Owner')
def cancel_production(rid):
    conn = db()
    try:
        run = conn.execute('SELECT * FROM production_runs WHERE id=?', (rid,)).fetchone()
        if not run:
            raise ValueError('Production run not found.')
        if run['status'] not in ('Planned', 'In Progress'):
            raise ValueError('Completed runs cannot be cancelled.')
        conn.execute("UPDATE production_runs SET status='Cancelled' WHERE id=?", (rid,))
        log(conn, 'Cancelled production', 'ProductionRun', rid, run['batch_no'])
        conn.commit()
        flash(f'Production plan #{rid} cancelled.', 'success')
    except Exception as exc:
        conn.rollback()
        flash_operation_error(exc)
    conn.close()
    return redirect(url_for('production'))


@app.route('/production/create', methods=['POST'])
@login_required
@roles('Production', 'Admin', 'Owner')
def create_production():
    conn = db()
    try:
        run_id = request.form.get('run_id', '').strip()
        existing_run = None
        if run_id:
            existing_run = conn.execute('SELECT * FROM production_runs WHERE id=?', (int(run_id),)).fetchone()
            if not existing_run:
                raise ValueError('Selected production plan was not found.')
            if existing_run['status'] not in ('Planned', 'In Progress'):
                raise ValueError('Only Planned or In Progress runs can be completed.')
            product_id = existing_run['product_id']
        else:
            product_id = int(request.form.get('product_id', 1))

        product = conn.execute('SELECT * FROM products WHERE id=?', (product_id,)).fetchone()
        if not product:
            raise ValueError('Product not found.')
        bom_rows = conn.execute(
            'SELECT b.*, m.name, m.unit FROM bom_items b JOIN materials m ON m.id=b.material_id WHERE b.product_id=? ORDER BY b.id',
            (product_id,),
        ).fetchall()
        _execute_production_completion(conn, product, bom_rows, request.form, existing_run=existing_run)
        conn.commit()
        flash('Production run completed. Raw materials and finished-goods stock updated.', 'success')
    except Exception as exc:
        conn.rollback()
        flash_operation_error(exc)
    conn.close()
    return redirect(url_for('production'))


@app.route('/production/bom/save', methods=['POST'])
@login_required
@roles('Production', 'Admin', 'Owner')
def save_bom_item():
    conn = db()
    try:
        product_id = int(request.form['product_id'])
        material_id = int(request.form['material_id'])
        qty = dec(request.form['qty'])
        if qty <= 0:
            raise ValueError('BOM quantity must be greater than zero.')
        mat = conn.execute('SELECT * FROM materials WHERE id=?', (material_id,)).fetchone()
        prod = conn.execute('SELECT * FROM products WHERE id=?', (product_id,)).fetchone()
        if not mat or not prod:
            raise ValueError('Select a valid product and material.')
        existing = conn.execute(
            'SELECT id FROM bom_items WHERE product_id=? AND material_id=?',
            (product_id, material_id),
        ).fetchone()
        if existing:
            conn.execute('UPDATE bom_items SET qty=?, unit=? WHERE id=?', (fmt(qty), mat['unit'], existing['id']))
            log(conn, 'Updated BOM item', 'BOM', existing['id'], f'{prod["name"]}: {mat["name"]} = {fmt(qty)} {mat["unit"]}')
        else:
            cur = conn.execute(
                'INSERT INTO bom_items(product_id,material_id,qty,unit) VALUES(?,?,?,?)',
                (product_id, material_id, fmt(qty), mat['unit']),
            )
            log(conn, 'Added BOM item', 'BOM', cur.lastrowid, f'{prod["name"]}: {mat["name"]} = {fmt(qty)} {mat["unit"]}')
        conn.commit()
        flash(f'BOM updated for {prod["name"]}.', 'success')
    except Exception as exc:
        conn.rollback()
        flash_operation_error(exc)
    conn.close()
    return redirect(url_for('production', product_id=request.form.get('product_id', 1)))


@app.route('/production/bom/<int:bid>/delete', methods=['POST'])
@login_required
@roles('Production', 'Admin', 'Owner')
def delete_bom_item(bid):
    conn = db()
    pid = 1
    try:
        item = conn.execute('SELECT * FROM bom_items WHERE id=?', (bid,)).fetchone()
        if not item:
            raise ValueError('BOM item not found.')
        pid = item['product_id']
        conn.execute('DELETE FROM bom_items WHERE id=?', (bid,))
        log(conn, 'Removed BOM item', 'BOM', bid, f'Product #{pid}, Material #{item["material_id"]}')
        conn.commit()
        flash('BOM item removed.', 'success')
    except Exception as exc:
        conn.rollback()
        flash_operation_error(exc)
    conn.close()
    return redirect(url_for('production', product_id=pid))


@app.route('/products/create', methods=['POST'])
@login_required
@roles('Production', 'Admin', 'Owner')
def create_product():
    conn = db()
    try:
        name = request.form.get('name', '').strip()
        pack_size = request.form.get('pack_size', '').strip()
        price_paise = parse_rupees_to_paise(request.form['selling_price'], allow_zero=False)
        gst_rate = dec(request.form.get('gst_rate', '5'))
        hsn_code = request.form.get('hsn_code', '2106').strip() or '2106'
        batch_size = int(request.form.get('batch_size', 200))
        reorder_level = int(request.form.get('reorder_level', 50))
        if not name or not pack_size or batch_size < 1 or reorder_level < 0 or gst_rate < 0:
            raise ValueError('Enter valid product details.')
        cur = conn.execute(
            'INSERT INTO products(name,pack_size,selling_price_paise,gst_rate,hsn_code,batch_size,reorder_level) VALUES(?,?,?,?,?,?,?)',
            (name, pack_size, price_paise, fmt(gst_rate), hsn_code, batch_size, reorder_level),
        )
        log(conn, 'Created', 'Product', cur.lastrowid, f'{name} ({pack_size})')
        conn.commit()
        flash(f'Product {name} ({pack_size}) added.', 'success')
        conn.close()
        return redirect(url_for('production', product_id=cur.lastrowid))
    except Exception as exc:
        conn.rollback()
        flash_operation_error(exc)
        conn.close()
        return redirect(url_for('production'))


@app.route('/purchases')
@login_required
@roles('Production', 'Admin', 'Owner', 'Auditor')
def purchases():
    conn = db()
    mats = conn.execute('SELECT * FROM materials ORDER BY name').fetchall()
    sups = conn.execute('SELECT * FROM suppliers ORDER BY name').fetchall()
    pos = conn.execute(
        '''
        SELECT po.*, s.name supplier_name, m.name material_name, m.unit
        FROM purchase_orders po
        JOIN suppliers s ON s.id=po.supplier_id
        JOIN materials m ON m.id=po.material_id
        ORDER BY po.id DESC
        '''
    ).fetchall()
    rows = conn.execute(
        '''
        SELECT p.*, m.name, m.unit, s.name supplier_name, po.po_no
        FROM purchases p
        JOIN materials m ON m.id=p.material_id
        LEFT JOIN suppliers s ON s.id=p.supplier_id
        LEFT JOIN purchase_orders po ON po.id=p.purchase_order_id
        ORDER BY p.id DESC
        '''
    ).fetchall()
    conn.close()
    return render_template('purchases.html', materials=mats, suppliers=sups, purchase_orders=pos, purchases=rows)


@app.route('/suppliers/create', methods=['POST'])
@login_required
@roles('Production', 'Admin', 'Owner')
def create_supplier():
    conn = db()
    try:
        name = request.form.get('name', '').strip()
        contact = request.form.get('contact_person', '').strip()
        phone = request.form.get('phone', '').strip()
        email = request.form.get('email', '').strip()
        state = request.form.get('state', 'Tamil Nadu').strip() or 'Tamil Nadu'
        gstin = request.form.get('gstin', '').strip().upper()
        if not name:
            raise ValueError('Supplier name is required.')
        if gstin and not GSTIN_RE.match(gstin):
            raise ValueError('Supplier GSTIN must be a valid 15-character format.')
        cur = conn.execute(
            'INSERT INTO suppliers(name,contact_person,phone,email,state,gstin) VALUES(?,?,?,?,?,?)',
            (name, contact, phone, email, state, gstin),
        )
        log(conn, 'Created', 'Supplier', cur.lastrowid, name)
        conn.commit()
        flash(f'Supplier {name} added.', 'success')
    except Exception as exc:
        conn.rollback()
        flash_operation_error(exc)
    conn.close()
    return redirect(url_for('purchases'))


@app.route('/purchase-orders/create', methods=['POST'])
@login_required
@roles('Production', 'Admin', 'Owner')
def create_purchase_order():
    conn = db()
    try:
        supplier_id = int(request.form['supplier_id'])
        material_id = int(request.form['material_id'])
        qty = dec(request.form['ordered_qty'])
        rate = parse_rupees_to_paise(request.form['expected_rate'])
        expected_date = request.form.get('expected_date', '').strip()
        note = request.form.get('note', '').strip()
        if qty <= 0:
            raise ValueError('Ordered quantity must be positive.')
        sup = conn.execute('SELECT name FROM suppliers WHERE id=?', (supplier_id,)).fetchone()
        mat = conn.execute('SELECT name, unit FROM materials WHERE id=?', (material_id,)).fetchone()
        if not sup or not mat:
            raise ValueError('Select a valid supplier and material.')
        po_no = next_document_number(conn, 'purchase_orders', 'po_no', 'PO-')
        cur = conn.execute(
            '''
            INSERT INTO purchase_orders(po_no,supplier_id,material_id,ordered_qty,expected_rate_paise,status,expected_date,note,created_by)
            VALUES(?,?,?,?,?,'Ordered',?,?,?)
            ''',
            (po_no, supplier_id, material_id, fmt(qty), rate, expected_date, note, session.get('uid')),
        )
        log(conn, 'Created', 'PurchaseOrder', cur.lastrowid, f'{po_no} · {sup["name"]} · {fmt(qty)} {mat["unit"]} {mat["name"]}')
        conn.commit()
        flash(f'Purchase order {po_no} created.', 'success')
    except Exception as exc:
        conn.rollback()
        flash_operation_error(exc)
    conn.close()
    return redirect(url_for('purchases'))


def _record_purchase_receipt(conn, material_id, qty, rate_paise, supplier_id=None, po_id=None, note=''):
    mat = conn.execute('SELECT id, name, unit, rate_paise FROM materials WHERE id=?', (material_id,)).fetchone()
    if not mat:
        raise ValueError('Material not found.')
    old_qty = qty_balance(conn, material_id=material_id)
    old_rate = Decimal(mat['rate_paise'])
    if old_qty + qty > 0:
        weighted = int(((old_qty * old_rate + qty * Decimal(rate_paise)) / (old_qty + qty)).quantize(Decimal('1'), rounding=ROUND_HALF_UP))
    else:
        weighted = rate_paise
    cur = conn.execute(
        'INSERT INTO purchases(material_id,qty,rate_paise,supplier_id,purchase_order_id,note) VALUES(?,?,?,?,?,?)',
        (material_id, fmt(qty), rate_paise, supplier_id, po_id, note),
    )
    pid = cur.lastrowid
    conn.execute(
        "INSERT INTO stock_ledger(material_id,movement_type,qty,source_type,source_id,note) VALUES(?,'RECEIPT',?,'Purchase',?,?)",
        (material_id, fmt(qty), str(pid), note or 'Purchase receipt'),
    )
    conn.execute('UPDATE materials SET rate_paise=? WHERE id=?', (weighted, material_id))
    log(conn, 'Recorded purchase', 'Purchase', pid, f'{fmt(qty)} {mat["unit"]} {mat["name"]} @ {money(rate_paise)}')
    return pid


@app.route('/purchase-orders/<int:poid>/receive', methods=['POST'])
@login_required
@roles('Production', 'Admin', 'Owner')
def receive_purchase_order(poid):
    conn = db()
    try:
        po = conn.execute('SELECT * FROM purchase_orders WHERE id=?', (poid,)).fetchone()
        if not po:
            raise ValueError('Purchase order not found.')
        if po['status'] != 'Ordered':
            raise ValueError(f'Purchase order {po["po_no"]} has status {po["status"]} and cannot be received.')
        qty = dec(request.form.get('qty') or po['ordered_qty'])
        rate = parse_rupees_to_paise(request.form['rate']) if request.form.get('rate') else po['expected_rate_paise']
        if qty <= 0:
            raise ValueError('Received quantity must be positive.')
        _record_purchase_receipt(
            conn,
            po['material_id'],
            qty,
            rate,
            supplier_id=po['supplier_id'],
            po_id=poid,
            note=f'Received against {po["po_no"]}',
        )
        conn.execute("UPDATE purchase_orders SET status='Received', received_at=CURRENT_TIMESTAMP WHERE id=?", (poid,))
        log(conn, 'Received PO', 'PurchaseOrder', poid, f'{po["po_no"]} · {fmt(qty)}')
        conn.commit()
        flash(f'Purchase order {po["po_no"]} received into stock.', 'success')
    except Exception as exc:
        conn.rollback()
        flash_operation_error(exc)
    conn.close()
    return redirect(url_for('purchases'))


@app.route('/purchase-orders/<int:poid>/cancel', methods=['POST'])
@login_required
@roles('Production', 'Admin', 'Owner')
def cancel_purchase_order(poid):
    conn = db()
    try:
        po = conn.execute('SELECT * FROM purchase_orders WHERE id=?', (poid,)).fetchone()
        if not po:
            raise ValueError('Purchase order not found.')
        if po['status'] != 'Ordered':
            raise ValueError('Only open purchase orders can be cancelled.')
        conn.execute("UPDATE purchase_orders SET status='Cancelled' WHERE id=?", (poid,))
        log(conn, 'Cancelled PO', 'PurchaseOrder', poid, po['po_no'])
        conn.commit()
        flash(f'Purchase order {po["po_no"]} cancelled.', 'success')
    except Exception as exc:
        conn.rollback()
        flash_operation_error(exc)
    conn.close()
    return redirect(url_for('purchases'))


@app.route('/purchases/create', methods=['POST'])
@login_required
@roles('Production', 'Admin', 'Owner')
def create_purchase():
    conn = db()
    try:
        mid = int(request.form['material_id'])
        q = dec(request.form['qty'])
        rate = parse_rupees_to_paise(request.form['rate'])
        sid_raw = request.form.get('supplier_id', '').strip()
        supplier_id = int(sid_raw) if sid_raw else None
        note = request.form.get('note', '').strip()
        if q <= 0:
            raise ValueError('Quantity must be greater than zero.')
        _record_purchase_receipt(conn, mid, q, rate, supplier_id=supplier_id, note=note)
        conn.commit()
        flash('Purchase recorded and stock updated.', 'success')
    except Exception as exc:
        conn.rollback()
        flash_operation_error(exc)
    conn.close()
    return redirect(url_for('purchases'))


@app.route('/invoices')
@login_required
@roles('Admin', 'Owner', 'Auditor')
def invoices():
    conn = db()
    rows = conn.execute(
        '''
        SELECT i.*, cu.name customer, cu.state, o.id order_id, o.status order_status,
               oi.qty ordered_qty, p.name product_name, p.pack_size,
               COALESCE((SELECT SUM(d.qty) FROM dispatches d WHERE d.order_id=o.id), 0) dispatched_qty,
               COALESCE((SELECT SUM(pm.amount_paise) FROM payments pm WHERE pm.invoice_id=i.id), 0) paid_paise
        FROM invoices i
        JOIN orders o ON o.id=i.order_id
        JOIN customers cu ON cu.id=o.customer_id
        JOIN order_items oi ON oi.order_id=o.id
        JOIN products p ON p.id=oi.product_id
        ORDER BY i.id DESC
        '''
    ).fetchall()
    conn.close()
    return render_template('invoices.html', invoices=rows)


@app.route('/invoices/<int:iid>/dispatch', methods=['POST'])
@login_required
@roles('Admin', 'Owner')
def dispatch(iid):
    conn = db()
    try:
        inv = conn.execute('SELECT * FROM invoices WHERE id=?', (iid,)).fetchone()
        if not inv:
            raise ValueError('Invoice not found.')
        item = conn.execute(
            'SELECT oi.*, o.id oid FROM order_items oi JOIN orders o ON o.id=oi.order_id WHERE o.id=?',
            (inv['order_id'],),
        ).fetchone()
        if not item:
            raise ValueError('Order item not found.')
        already = conn.execute('SELECT COALESCE(SUM(qty),0) n FROM dispatches WHERE order_id=?', (inv['order_id'],)).fetchone()['n']
        remaining = item['qty'] - already
        if remaining <= 0:
            raise ValueError('Order is already fully dispatched.')
        qty = int(request.form.get('qty') or remaining)
        if qty < 1 or qty > remaining:
            raise ValueError(f'Dispatch quantity must be between 1 and {remaining}.')
        if qty_balance(conn, product_id=item['product_id']) < qty:
            raise ValueError('Insufficient finished-goods stock.')
        note = request.form.get('note', '').strip()
        cur = conn.execute(
            'INSERT INTO dispatches(order_id,product_id,qty,note,created_by) VALUES(?,?,?,?,?)',
            (inv['order_id'], item['product_id'], qty, note, session.get('uid')),
        )
        did = cur.lastrowid
        conn.execute(
            "INSERT INTO stock_ledger(product_id,movement_type,qty,source_type,source_id,note) VALUES(?,'SALE',?,'Dispatch',?,?)",
            (item['product_id'], str(qty), str(did), note or 'Goods dispatched'),
        )
        new_status = 'Dispatched' if already + qty >= item['qty'] else 'Partially Dispatched'
        conn.execute('UPDATE orders SET status=?, updated_at=CURRENT_TIMESTAMP WHERE id=?', (new_status, inv['order_id']))
        log(conn, 'Recorded dispatch', 'Dispatch', did, f'{inv["invoice_no"]} · {qty} packets ({new_status})')
        conn.commit()
        flash(f'{qty} packets dispatched ({new_status}).', 'success')
    except Exception as exc:
        conn.rollback()
        flash_operation_error(exc)
    conn.close()
    return redirect(url_for('invoices'))


@app.route('/payments')
@login_required
@roles('Admin', 'Owner', 'Auditor')
def payments():
    conn = db()
    rows = conn.execute(
        'SELECT p.*, cu.name customer, i.invoice_no FROM payments p JOIN customers cu ON cu.id=p.customer_id JOIN invoices i ON i.id=p.invoice_id ORDER BY p.id DESC'
    ).fetchall()
    inv = conn.execute(
        '''
        SELECT i.id, i.invoice_no, i.total_paise, i.created_at, cu.name customer,
               COALESCE((SELECT SUM(amount_paise) FROM payments WHERE invoice_id=i.id), 0) paid
        FROM invoices i
        JOIN orders o ON o.id=i.order_id
        JOIN customers cu ON cu.id=o.customer_id
        ORDER BY i.id DESC
        '''
    ).fetchall()
    total_invoiced = sum(i['total_paise'] for i in inv)
    total_collected = sum(i['paid'] for i in inv)
    summary = {
        'invoiced': money(total_invoiced),
        'collected': money(total_collected),
        'outstanding': money(max(total_invoiced - total_collected, 0)),
        'open_count': sum(1 for i in inv if i['total_paise'] > i['paid']),
    }
    conn.close()
    return render_template('payments.html', payments=rows, invoices=inv, summary=summary)


@app.route('/payments/create', methods=['POST'])
@login_required
@roles('Admin', 'Owner')
def create_payment():
    conn = db()
    try:
        iid = int(request.form['invoice_id'])
        amount = parse_rupees_to_paise(request.form['amount'], allow_zero=False)
        mode = request.form.get('mode', 'Bank Transfer').strip() or 'Bank Transfer'
        reference_no = request.form.get('reference_no', '').strip()
        note = request.form.get('note', '').strip()
        inv = conn.execute(
            'SELECT i.*, o.customer_id FROM invoices i JOIN orders o ON o.id=i.order_id WHERE i.id=?',
            (iid,),
        ).fetchone()
        if not inv:
            raise ValueError('Invoice not found.')
        paid = conn.execute('SELECT COALESCE(SUM(amount_paise),0) n FROM payments WHERE invoice_id=?', (iid,)).fetchone()['n']
        balance = inv['total_paise'] - paid
        if amount > balance:
            raise ValueError(f'Payment cannot exceed the outstanding invoice balance ({money(balance)}).')
        cur = conn.execute(
            'INSERT INTO payments(customer_id,invoice_id,amount_paise,mode,reference_no,note) VALUES(?,?,?,?,?,?)',
            (inv['customer_id'], iid, amount, mode, reference_no, note),
        )
        log(conn, 'Recorded payment', 'Payment', cur.lastrowid, f'{inv["invoice_no"]} · {money(amount)} ({mode})')
        conn.commit()
        flash('Payment recorded. Outstanding balance updated.', 'success')
    except Exception as exc:
        conn.rollback()
        flash_operation_error(exc)
    conn.close()
    return redirect(url_for('payments'))


@app.route('/inventory')
@login_required
def inventory():
    conn = db()
    material_rows = material_stock_list(conn)
    product_rows = product_stock_list(conn)
    movement_filter = request.args.get('movement', '').strip()
    query = '''
        SELECT l.*, m.name material, m.unit material_unit, p.name product, p.pack_size
        FROM stock_ledger l
        LEFT JOIN materials m ON m.id=l.material_id
        LEFT JOIN products p ON p.id=l.product_id
        WHERE 1=1
    '''
    params = []
    if movement_filter:
        query += ' AND l.movement_type=?'
        params.append(movement_filter)
    ledger = conn.execute(query + ' ORDER BY l.id DESC LIMIT 200', params).fetchall()
    conn.close()
    return render_template(
        'inventory.html',
        materials=material_rows,
        products=product_rows,
        ledger=ledger,
        movement_filter=movement_filter,
        low_stock_materials=[m for m in material_rows if m['low_stock']],
        low_stock_products=[p for p in product_rows if p['low_stock']],
    )


@app.route('/inventory/adjust', methods=['POST'])
@login_required
@roles('Production', 'Admin', 'Owner')
def adjust_inventory():
    conn = db()
    try:
        item_type = request.form.get('item_type', 'material')
        item_id = int(request.form['item_id'])
        direction = request.form.get('direction', 'ADJUST_IN')
        qty = dec(request.form['qty'])
        note = request.form.get('note', '').strip()
        if direction not in ('ADJUST_IN', 'ADJUST_OUT'):
            raise ValueError('Invalid adjustment type.')
        if qty <= 0:
            raise ValueError('Adjustment quantity must be positive.')
        if not note:
            raise ValueError('A reason is required for stock adjustments.')
        if item_type == 'product':
            prod = conn.execute('SELECT id, name FROM products WHERE id=?', (item_id,)).fetchone()
            if not prod:
                raise ValueError('Product not found.')
            if qty != int(qty):
                raise ValueError('Finished product quantity must be a whole number.')
            bal = qty_balance(conn, product_id=item_id)
            if direction == 'ADJUST_OUT' and bal < qty:
                raise ValueError(f'Cannot deduct {int(qty)}; only {int(bal)} available.')
            conn.execute(
                "INSERT INTO stock_ledger(product_id,movement_type,qty,source_type,source_id,note) VALUES(?,?,?,'Adjustment','MANUAL',?)",
                (item_id, direction, str(int(qty)), note),
            )
            log(conn, 'Adjusted stock', 'Product', item_id, f'{prod["name"]} {direction} {int(qty)}: {note}')
        else:
            mat = conn.execute('SELECT id, name, unit FROM materials WHERE id=?', (item_id,)).fetchone()
            if not mat:
                raise ValueError('Material not found.')
            bal = qty_balance(conn, material_id=item_id)
            if direction == 'ADJUST_OUT' and bal < qty:
                raise ValueError(f'Cannot deduct {fmt(qty)} {mat["unit"]}; only {fmt(bal)} available.')
            conn.execute(
                "INSERT INTO stock_ledger(material_id,movement_type,qty,source_type,source_id,note) VALUES(?,?,?,'Adjustment','MANUAL',?)",
                (item_id, direction, fmt(qty), note),
            )
            log(conn, 'Adjusted stock', 'Material', item_id, f'{mat["name"]} {direction} {fmt(qty)} {mat["unit"]}: {note}')
        conn.commit()
        flash('Stock adjustment posted to ledger.', 'success')
    except Exception as exc:
        conn.rollback()
        flash_operation_error(exc)
    conn.close()
    return redirect(url_for('inventory'))


@app.route('/materials/create', methods=['POST'])
@login_required
@roles('Production', 'Admin', 'Owner')
def create_material():
    conn = db()
    try:
        name = request.form.get('name', '').strip()
        unit = request.form.get('unit', '').strip()
        category = request.form.get('category', 'Raw').strip() or 'Raw'
        rate_paise = parse_rupees_to_paise(request.form.get('rate', '0') or '0')
        opening = dec(request.form.get('opening_qty', '0') or '0')
        reorder = dec(request.form.get('reorder_level', '10') or '10')
        if not name or not unit or opening < 0 or reorder < 0:
            raise ValueError('Enter valid material name, unit, and non-negative quantities.')
        cur = conn.execute(
            'INSERT INTO materials(name,unit,rate_paise,opening_qty,category,reorder_level) VALUES(?,?,?,?,?,?)',
            (name, unit, rate_paise, fmt(opening), category, fmt(reorder)),
        )
        mid = cur.lastrowid
        if opening > 0:
            conn.execute(
                "INSERT INTO stock_ledger(material_id,movement_type,qty,source_type,source_id,note) VALUES(?,'OPENING',?,'Master','OPENING','Initial opening balance')",
                (mid, fmt(opening)),
            )
        log(conn, 'Created', 'Material', mid, f'{name} ({unit})')
        conn.commit()
        flash(f'Material {name} added.', 'success')
    except Exception as exc:
        conn.rollback()
        flash_operation_error(exc)
    conn.close()
    return redirect(url_for('inventory'))


@app.route('/reports')
@login_required
@roles('Auditor', 'Admin', 'Owner')
def reports():
    conn = db()
    from_date = request.args.get('from_date', '').strip()
    to_date = request.args.get('to_date', '').strip()

    inv_sql = '''
        SELECT i.*, cu.name customer, cu.state,
               COALESCE((SELECT SUM(p.amount_paise) FROM payments p WHERE p.invoice_id=i.id), 0) paid_paise
        FROM invoices i
        JOIN orders o ON o.id=i.order_id
        JOIN customers cu ON cu.id=o.customer_id
        WHERE 1=1
    '''
    inv_params = []
    if from_date:
        inv_sql += ' AND substr(i.created_at,1,10) >= ?'
        inv_params.append(from_date)
    if to_date:
        inv_sql += ' AND substr(i.created_at,1,10) <= ?'
        inv_params.append(to_date)
    invoices_list = conn.execute(inv_sql + ' ORDER BY i.id DESC', inv_params).fetchall()

    prod_sql = 'SELECT r.*, p.name product_name, p.pack_size FROM production_runs r JOIN products p ON p.id=r.product_id WHERE 1=1'
    prod_params = []
    if from_date:
        prod_sql += ' AND substr(r.created_at,1,10) >= ?'
        prod_params.append(from_date)
    if to_date:
        prod_sql += ' AND substr(r.created_at,1,10) <= ?'
        prod_params.append(to_date)
    prod_raw = conn.execute(prod_sql + ' ORDER BY r.id DESC', prod_params).fetchall()
    prod = [compute_run_metrics(conn, r) for r in prod_raw]

    pay_sql = 'SELECT p.*, cu.name customer, i.invoice_no FROM payments p JOIN customers cu ON cu.id=p.customer_id JOIN invoices i ON i.id=p.invoice_id WHERE 1=1'
    pay_params = []
    if from_date:
        pay_sql += ' AND substr(p.created_at,1,10) >= ?'
        pay_params.append(from_date)
    if to_date:
        pay_sql += ' AND substr(p.created_at,1,10) <= ?'
        pay_params.append(to_date)
    payment_rows = conn.execute(pay_sql + ' ORDER BY p.id DESC', pay_params).fetchall()

    mat_stock = material_stock_list(conn)
    prod_stock = product_stock_list(conn)
    purchases_total = sum(
        int((dec(r['qty']) * Decimal(r['rate_paise'])).quantize(Decimal('1'), rounding=ROUND_HALF_UP))
        for r in conn.execute('SELECT qty, rate_paise FROM purchases').fetchall()
    )
    collections = sum(r['amount_paise'] for r in payment_rows)
    total_sales = sum(r['total_paise'] for r in invoices_list)
    total_outstanding = sum(max(r['total_paise'] - r['paid_paise'], 0) for r in invoices_list)
    conn.close()
    return render_template(
        'reports.html',
        invoices=invoices_list,
        production=prod,
        payments=payment_rows,
        stock=mat_stock,
        products=prod_stock,
        finished=sum(p['qty'] for p in prod_stock),
        purchases_total=money(purchases_total),
        collections=money(collections),
        total_sales=money(total_sales),
        total_outstanding=money(total_outstanding),
        from_date=from_date,
        to_date=to_date,
    )


def _csv_response(filename, headers, rows):
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(headers)
    for row in rows:
        writer.writerow(row)
    resp = make_response(out.getvalue())
    resp.headers['Content-Type'] = 'text/csv; charset=utf-8'
    resp.headers['Content-Disposition'] = f'attachment; filename={filename}'
    return resp


@app.route('/reports/sales.csv')
@login_required
@roles('Auditor', 'Admin', 'Owner')
def sales_csv():
    conn = db()
    rows = conn.execute(
        '''
        SELECT i.invoice_no, cu.name customer, cu.state, i.taxable_paise, i.cgst_paise, i.sgst_paise, i.igst_paise, i.total_paise, i.created_at
        FROM invoices i
        JOIN orders o ON o.id=i.order_id
        JOIN customers cu ON cu.id=o.customer_id
        ORDER BY i.id DESC
        '''
    ).fetchall()
    conn.close()
    data = [
        [r['invoice_no'], r['customer'], r['state']]
        + [f"{r[k] / 100:.2f}" for k in ('taxable_paise', 'cgst_paise', 'sgst_paise', 'igst_paise', 'total_paise')]
        + [r['created_at']]
        for r in rows
    ]
    return _csv_response('sales-register.csv', ['Invoice', 'Customer', 'State', 'Taxable (INR)', 'CGST', 'SGST', 'IGST', 'Total', 'Date'], data)


@app.route('/reports/production.csv')
@login_required
@roles('Auditor', 'Admin', 'Owner')
def production_csv():
    conn = db()
    rows = conn.execute(
        'SELECT r.*, p.name product_name, p.pack_size FROM production_runs r JOIN products p ON p.id=r.product_id ORDER BY r.id DESC'
    ).fetchall()
    computed = [compute_run_metrics(conn, r) for r in rows]
    conn.close()
    data = [
        [
            r['id'],
            r['batch_no'] or f"RUN-{r['id']}",
            f"{r['product_name']} {r['pack_size']}",
            r['status'],
            r['expected_output'],
            r['actual_output'],
            f"{r['yield_variance']:.2f}%",
            f"{r['total_cost_paise'] / 100:.2f}",
            f"{r['cost_per_packet']:.2f}",
            r['variance_summary'],
            r['created_at'],
        ]
        for r in computed
    ]
    return _csv_response(
        'production-report.csv',
        ['Run ID', 'Batch No', 'Product', 'Status', 'Expected', 'Actual Good', 'Yield Variance', 'Total Cost (INR)', 'Cost/Packet (INR)', 'Material Variances', 'Date'],
        data,
    )


@app.route('/reports/inventory.csv')
@login_required
@roles('Auditor', 'Admin', 'Owner')
def inventory_csv():
    conn = db()
    mats = material_stock_list(conn)
    prods = product_stock_list(conn)
    conn.close()
    data = [
        ['Material', m['name'], m['category'], m['qty'], m['unit'], m['reorder_level'], 'LOW STOCK' if m['low_stock'] else 'OK', f"{m['rate_paise'] / 100:.2f}", f"{m['value_paise'] / 100:.2f}"]
        for m in mats
    ]
    for p in prods:
        data.append(
            ['Finished Product', f"{p['name']} ({p['pack_size']})", 'Finished', str(p['qty']), 'packet', str(p['reorder_level']), 'LOW STOCK' if p['low_stock'] else 'OK', f"{p['selling_price_paise'] / 100:.2f}", f"{p['qty'] * p['selling_price_paise'] / 100:.2f}"]
        )
    return _csv_response(
        'inventory-report.csv',
        ['Type', 'Item', 'Category', 'Available Qty', 'Unit', 'Reorder Level', 'Status', 'Unit Rate (INR)', 'Valuation (INR)'],
        data,
    )


@app.route('/reports/payments.csv')
@login_required
@roles('Auditor', 'Admin', 'Owner')
def payments_csv():
    conn = db()
    rows = conn.execute(
        '''
        SELECT i.invoice_no, cu.name customer, i.total_paise,
               COALESCE((SELECT SUM(p.amount_paise) FROM payments p WHERE p.invoice_id=i.id), 0) paid_paise,
               i.created_at
        FROM invoices i
        JOIN orders o ON o.id=i.order_id
        JOIN customers cu ON cu.id=o.customer_id
        ORDER BY i.id DESC
        '''
    ).fetchall()
    conn.close()
    data = []
    for r in rows:
        bal = r['total_paise'] - r['paid_paise']
        status = 'Paid' if bal <= 0 else ('Partial' if r['paid_paise'] > 0 else 'Unpaid')
        data.append(
            [r['invoice_no'], r['customer'], f"{r['total_paise'] / 100:.2f}", f"{r['paid_paise'] / 100:.2f}", f"{bal / 100:.2f}", status, r['created_at']]
        )
    return _csv_response(
        'payments-report.csv',
        ['Invoice No', 'Customer', 'Invoice Total (INR)', 'Collected (INR)', 'Outstanding (INR)', 'Status', 'Invoice Date'],
        data,
    )


@app.route('/invoice/<int:iid>.pdf')
@login_required
@roles('Admin', 'Owner', 'Auditor')
def invoice_pdf(iid):
    conn = db()
    r = conn.execute(
        '''
        SELECT i.*, cu.name customer, cu.state, cu.gstin, cu.address customer_address,
               pr.name product, pr.pack_size, pr.hsn_code, pr.gst_rate, oi.qty, oi.unit_price_paise,
               o.status order_status,
               COALESCE((SELECT SUM(p.amount_paise) FROM payments p WHERE p.invoice_id=i.id), 0) paid_paise
        FROM invoices i
        JOIN orders o ON o.id=i.order_id
        JOIN customers cu ON cu.id=o.customer_id
        JOIN order_items oi ON oi.order_id=o.id
        JOIN products pr ON pr.id=oi.product_id
        WHERE i.id=?
        ''',
        (iid,),
    ).fetchone()
    if r:
        log(conn, 'Viewed printable invoice', 'Invoice', iid, r['invoice_no'])
        conn.commit()
    conn.close()
    if not r:
        return render_template('error.html', code=404, title='Invoice Not Found', message='The requested tax invoice does not exist.'), 404
    return render_template(
        'invoice_print.html',
        r=r,
        money=money,
        amount_words=_amount_in_words(r['total_paise']),
        factory={
            'name': FACTORY_NAME,
            'state': FACTORY_STATE,
            'gstin': FACTORY_GSTIN,
            'address': FACTORY_ADDRESS,
        },
    )


@app.route('/audit-log')
@login_required
@roles('Admin', 'Owner', 'Auditor')
def audit_log():
    conn = db()
    entity_filter = request.args.get('entity', '').strip()
    user_filter = request.args.get('user_id', '').strip()
    search_q = request.args.get('q', '').strip()
    query = '''
        SELECT a.*, u.full_name, u.username, u.role user_role
        FROM audit_log a
        LEFT JOIN users u ON u.id=a.user_id
        WHERE 1=1
    '''
    params = []
    if entity_filter:
        query += ' AND a.entity=?'
        params.append(entity_filter)
    if user_filter:
        query += ' AND a.user_id=?'
        params.append(int(user_filter))
    if search_q:
        like = f'%{search_q}%'
        query += ' AND (a.action LIKE ? OR a.details LIKE ? OR a.entity LIKE ? OR a.entity_id LIKE ?)'
        params.extend([like, like, like, like])
    rows = conn.execute(query + ' ORDER BY a.id DESC LIMIT 300', params).fetchall()
    entities = [r['entity'] for r in conn.execute('SELECT DISTINCT entity FROM audit_log ORDER BY entity').fetchall()]
    users_list = conn.execute('SELECT id, full_name, role FROM users ORDER BY full_name').fetchall()
    conn.close()
    return render_template(
        'audit.html',
        rows=rows,
        entities=entities,
        users=users_list,
        entity_filter=entity_filter,
        user_filter=user_filter,
        search_q=search_q,
    )


@app.route('/users')
@login_required
@roles('Owner', 'Admin')
def users():
    conn = db()
    rows = conn.execute('SELECT id, username, full_name, role, is_active, created_at FROM users ORDER BY id').fetchall()
    conn.close()
    return render_template('users.html', users=rows, valid_roles=VALID_ROLES)


@app.route('/users/create', methods=['POST'])
@login_required
@roles('Owner', 'Admin')
def create_user():
    conn = db()
    try:
        username = request.form.get('username', '').strip()
        full_name = request.form.get('full_name', '').strip()
        role_val = request.form.get('role', '').strip()
        password = request.form.get('password', '')
        if not username or not full_name or len(password) < 12:
            raise ValueError('Username, full name, and a password of at least 12 characters are required.')
        if role_val not in VALID_ROLES:
            raise ValueError('Invalid role selected.')
        if session.get('role') == 'Admin' and role_val == 'Owner':
            raise ValueError('Only an Owner can create another Owner account.')
        if conn.execute('SELECT id FROM users WHERE username=?', (username,)).fetchone():
            raise ValueError('That username is already taken.')
        cur = conn.execute(
            'INSERT INTO users(username,password_hash,full_name,role,is_active) VALUES(?,?,?,?,1)',
            (username, generate_password_hash(password), full_name, role_val),
        )
        log(conn, 'Created', 'User', cur.lastrowid, f'{username} ({role_val})')
        conn.commit()
        flash(f'User {username} ({role_val}) created.', 'success')
    except Exception as exc:
        conn.rollback()
        flash_operation_error(exc)
    conn.close()
    return redirect(url_for('users'))


@app.route('/users/<int:uid>/toggle', methods=['POST'])
@login_required
@roles('Owner', 'Admin')
def toggle_user(uid):
    conn = db()
    try:
        if uid == session.get('uid'):
            raise ValueError('You cannot deactivate your own account.')
        target = conn.execute('SELECT * FROM users WHERE id=?', (uid,)).fetchone()
        if not target:
            raise ValueError('User not found.')
        if target['role'] == 'Owner' and session.get('role') != 'Owner':
            raise ValueError('Only an Owner can change another Owner account.')
        new_state = 0 if target['is_active'] else 1
        conn.execute('UPDATE users SET is_active=? WHERE id=?', (new_state, uid))
        log(conn, 'Activated' if new_state else 'Deactivated', 'User', uid, target['username'])
        conn.commit()
        flash(f'User {target["username"]} {"activated" if new_state else "deactivated"}.', 'success')
    except Exception as exc:
        conn.rollback()
        flash_operation_error(exc)
    conn.close()
    return redirect(url_for('users'))


@app.errorhandler(404)
def not_found(_err):
    return render_template('error.html', code=404, title='Page Not Found', message='The page you requested could not be found.'), 404


@app.errorhandler(500)
def server_error(_err):
    return render_template('error.html', code=500, title='Unexpected Error', message='An internal error occurred. No sensitive details were exposed.'), 500


@app.context_processor
def inject():
    return {
        'money': money,
        'role': session.get('role'),
        'name': session.get('name'),
        'is_sales': is_sales_role(session.get('role')),
        'now_date': datetime.now().strftime('%d %b %Y'),
    }


if __name__ == '__main__':
    app.run(host='0.0.0.0', port=int(os.environ.get('PORT', 5000)), debug=False)
