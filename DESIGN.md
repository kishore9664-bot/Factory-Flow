# FactoryFlow Design

## Purpose and scope

FactoryFlow demonstrates an order-to-audit workflow for a small manufacturer. The application combines operational records in a Flask web service backed by SQLite. It is not a statutory accounting system and does not connect to external tax, payment, or procurement services.

## Application structure

- `app.py` owns route handling, role checks, validation, SQLite schema initialization/migrations, calculations, and CSV/print views.
- `templates/` contains server-rendered Jinja screens.
- `static/style.css` provides the responsive business UI; `static/app.js` handles small navigation and form interactions.
- `instance/factory.db` is created locally at startup by default. `DATABASE_PATH` can point to another writable SQLite file.

## Main records and relationships

- Users have a role and active/inactive status.
- Customers place orders; sales users are scoped to their own orders.
- Orders contain order items and may be approved into one unique invoice. Invoices track GST amounts, dispatches, and payments.
- Products have GST, HSN, reorder and batch settings. BOM items connect each product to materials and standard quantities.
- Production runs move through planned, in-progress, completed, or cancelled states. Completion records actual BOM consumption, good output, damaged packaging, overheads, and material variance.
- Suppliers have purchase orders. Receiving a purchase order creates a purchase receipt and ledger movement.
- The stock ledger is the source of truth for material and finished-goods quantities; adjustments require a reason.
- Audit entries identify the user, action, entity, reference, details, and timestamp.

## Inventory and costing

Balances are derived from ledger movement types:

`Opening + Receipts + Production In + Positive Adjustments - Issues - Dispatches - Negative Adjustments`

Quantities are stored as decimal text and calculated with Python `Decimal`. Money is stored as integer paise. Purchase receipts update the material's moving weighted-average rate. Production cost is estimated from actual issue quantities at the current material rate plus run-level labour and utilities.

## Invoice calculation

GST is calculated using the product's configured rate. Intra-state orders split tax into CGST and SGST; inter-state orders use IGST. The factory state is configurable. The printable invoice is an HTML page designed for browser printing; browser Print → Save as PDF creates a PDF file. There is no GSTN integration or statutory e-invoice generation.

## Security boundaries

- Passwords use Werkzeug password hashing.
- Session cookies are HTTP-only and same-site; secure-cookie mode is configurable for HTTPS deployment.
- Every state-changing form includes a CSRF token checked server-side.
- Route-level role decorators enforce the access matrix in addition to hiding navigation items.
- SQL statements use parameter binding for user-supplied values.
- Production deployments must provide a strong `SECRET_KEY`, disable demonstration account seeding, and bootstrap an Owner account with a separate strong credential.

## Deployment and operations

Render runs the Flask WSGI object with Gunicorn. Local SQLite storage is convenient for a demonstration but is ephemeral on Render's free service. A persistent disk must be mounted and `DATABASE_PATH` pointed inside it to retain records; one SQLite file should not be shared by horizontally scaled workers. Backups and restore tests are operational requirements for any non-demo deployment.

## Deliberate limitations

No external payment settlement, bank reconciliation, statutory returns, GSTN validation, e-way bill, production machine telemetry, supplier integrations, or multi-warehouse inventory is implemented. Tax compliance and business policies require validation before production use.
