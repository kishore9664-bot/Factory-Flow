# FactoryFlow — Order-to-Audit System

FactoryFlow is a Flask and SQLite demonstration application for manufacturing order operations. It connects customers and sales orders with production planning, BOM consumption, material purchasing, inventory movements, GST invoice preparation, payments, reports, and an audit trail.

## Features

- **Role-based access:** Owner, Admin, Sales, Production, and Auditor.
- **Sales:** customer records, order creation and editing before approval, order status and dispatch tracking.
- **Production:** product records, configurable BOM, planned/in-progress/completed runs, actual consumption, yield and cost summaries.
- **Purchasing:** supplier records, purchase orders, receipts, and moving weighted-average material valuation.
- **Inventory:** append-only stock ledger, receipts/issues/dispatches/adjustments, material and finished-product reorder alerts.
- **Invoicing and payments:** interstate/intrastate GST calculation, printable invoice page, payment allocation, and outstanding balances.
- **Reports and audit:** sales, production, inventory, and payment CSV exports; user-attributed activity history.
- Responsive server-rendered HTML with CSS and small vanilla JavaScript enhancements.

No external accounting, GSTN, payment-gateway, messaging, or e-invoice integration is implemented.

## Technology

- Python 3.10+
- Flask, Jinja templates, SQLite
- HTML5, CSS3, responsive layout, vanilla JavaScript
- Gunicorn for Render's Linux web service

## Run on Windows

Install Python 3.10 or later, then open PowerShell in the `order-to-audit` project directory:

```powershell
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
python app.py
```

Open [http://127.0.0.1:5000](http://127.0.0.1:5000) in your browser. Do not open `templates/login.html` directly from File Explorer: it is a Jinja template and must be served by Flask for its CSS, links, and forms to render. To use the convenience script instead, run `.\run.bat`; it creates/activates `.venv`, installs requirements, and starts the app.

If PowerShell prevents virtual-environment activation, run `python -m pip install -r requirements.txt` without activation and then `python app.py`, or use Command Prompt:

```bat
py -3 -m venv .venv
call .venv\Scripts\activate
python -m pip install -r requirements.txt
python app.py
```

The app initializes `instance/factory.db` and its demonstration data on first launch. Do not delete a database that contains business records.

## Demonstration accounts

The local demo database is seeded with these accounts when `SEED_DEMO_DATA` is enabled (the default outside Render):

| Role | Username | Password |
|---|---|---|
| Owner | `owner` | `owner123` |
| Admin | `admin` | `admin123` |
| Sales A | `salesA` | `sales123` |
| Sales B | `salesB` | `sales123` |
| Production | `production` | `prod123` |
| Auditor | `auditor` | `audit123` |

These credentials are strictly for a disposable demonstration database. Do not use them in a public or production deployment.

## Demonstration workflow

1. Sign in as Production and create a purchase order with a supplier, then receive it to post inventory.
2. Record a production plan, start it, and complete the run using the current BOM quantities and actual material consumption.
3. Sign in as Sales and create a customer/order. A submitted order can be edited before approval.
4. Sign in as Admin or Owner to approve the order; approval creates one invoice. Dispatch the order from the invoice register.
5. Record a payment against the invoice, then review the balance.
6. Use Reports to download sales, production, inventory, or payment CSVs. Review the audit trail for user-attributed actions.

## Configuration and security

The app reads `SECRET_KEY`, `DATABASE_PATH`, `SEED_DEMO_DATA`, `SESSION_COOKIE_SECURE`, and optional factory identity values from the environment. `.env.example` lists supported settings; it contains placeholders, not credentials.

- Set a long, random `SECRET_KEY` outside local development. Do not commit it.
- The Render Blueprint generates a secret key and disables demo accounts and sample business records.
- For a new non-demo database, set both `INITIAL_OWNER_USERNAME` and `INITIAL_OWNER_PASSWORD` before first startup. The password must be at least 12 characters. Those values create one Owner account only when the user table is empty.
- New accounts created in the application also require passwords of at least 12 characters. The short demo passwords are provisioned only in local demo mode.
- CSRF tokens are required on state-changing forms. Passwords are stored as Werkzeug hashes. Role permissions are checked in route handlers.
- Database and input errors should not be used to expose passwords or secrets. Review application logs privately for operational diagnostics.

## Deploy to Render

1. Push this project to a Git provider that Render can access.
2. Create a Render Blueprint from the repository using `render.yaml` (or create a Python web service with the settings below).
3. If prompted for `INITIAL_OWNER_PASSWORD`, choose a unique password of at least 12 characters. Do not use a demo password. The username defaults to `factory-owner`.
4. Deploy. The configured start command is `gunicorn app:app`; the service binds to Render's `PORT`.
5. For durable SQLite data, attach a persistent Render disk to the service at `/var/data` and set `DATABASE_PATH=/var/data/factory.db`. Confirm the disk is mounted before starting the service.

Equivalent service commands:

```text
Build: pip install -r requirements.txt
Start: gunicorn app:app
```

### SQLite persistence limitation

The default Render free web service does not provide a persistent disk. Its local filesystem may be replaced during deploys, restarts, or instance changes; therefore the SQLite database can be lost. Do not use this configuration for records that must be retained. Use a paid persistent disk with `DATABASE_PATH=/var/data/factory.db`, configure regular backups, or migrate to a managed database before real business use. A single SQLite file is also not suitable for horizontally scaled instances.

## Tests

Run the automated workflow tests from this directory:

```powershell
python -m unittest discover -s tests -v
```

The tests use isolated temporary SQLite files and do not alter the local demo database.

## Known limitations

- This is an internship/demo system, not a statutory accounting or tax product. Validate tax rates, HSN classifications, GST registration details, invoice numbering, and applicable compliance rules with a qualified professional.
- Invoice output is a print-optimized browser page; use the browser's Print → Save as PDF function. The application does not connect to GSTN or provide government-issued e-invoices.
- It does not integrate with banks, payment providers, accounting software, or external procurement systems.
- SQLite persistence and write concurrency depend on the deployment filesystem. Production use needs durable storage, backups, monitoring, access review, and a tested recovery process.
