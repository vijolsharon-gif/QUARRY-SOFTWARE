# Quarry & Crusher Management System — Phase 1 & Phase 2

Offline-first weighbridge, ticketing, GST billing, credit control, payments, live Excel integration, and Owner Mobile PWA for stone quarries/crushers (Tamil Nadu first).

## Folder structure
```
quarry/
├─ docker-compose.yml            local site (SQLite) and cloud (PostgreSQL) profiles
├─ docs/                         SCHEMA.md, API_ENDPOINTS.md, USER_GUIDE.md, ASSUMPTIONS.md
└─ backend/
   ├─ app/
   │  ├─ main.py  config.py  db.py  models.py  schemas.py  security.py  permissions.py
   │  ├─ deps.py (auth + RBAC)  audit.py (audit+sync queue)  numbering.py  sync_service.py  seed.py
   │  ├─ routers/ auth, masters, weighbridge, billing, excel, reports, sync, system
   │  ├─ services/ scale.py, camera.py, ticket.py, credit.py, invoice_pdf.py, notifications.py, excel_store.py
   │  ├─ i18n/ en.json ta.json         static/ index.html app.js owner.html owner.js manifest.json style.css
   ├─ alembic/ versions/0001_phase1_initial_schema.py, 0002_phase2_billing_and_excel.py
   ├─ scripts/backup.py  tests/  Dockerfile  requirements.txt  .env.example
```

## Run it (no hardware needed)
```bash
cd backend
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                                   # set QMS_SECRET_KEY
alembic upgrade head
python -m app.seed                                     # demo tenant: DEMO
uvicorn app.main:app --port 8000
```
Open http://localhost:8000 — demo logins (change before production): `DEMO` / `owner` `Owner@123`, `manager` `Manager@123` (PIN 1234), `operator` `Operator@123`.
Swagger: http://localhost:8000/docs. In simulator mode, use the "Set weight" box on the Weighbridge screen to play a truck.

Docker: `QMS_SECRET_KEY=$(openssl rand -hex 32) docker compose up -d local`.
Real hardware: `QMS_SCALE_MODE=serial QMS_SCALE_PORT=COM3 QMS_SCALE_BAUD=9600 QMS_SCALE_PARSER=essae`, `QMS_CAMERA_MODE=opencv` (+ `pip install opencv-python-headless`).

## Cloud + sync
Provision the cloud with the same tenant code (`python -m app.seed --code DEMO --no-demo-data`), log in there as an owner and use that user's token as `QMS_CLOUD_TOKEN` on the site PC with `QMS_CLOUD_URL=https://your-cloud`. Trigger `POST /api/sync/run` (the owner screen/cron can call it every few minutes).

## Backups
`python scripts/backup.py` daily (cron / Task Scheduler): consistent snapshot → gzip → Fernet-encrypted (`QMS_BACKUP_KEY`) → 30-day rotation. History is also in the cloud via sync, so local tampering cannot erase it.

## Owner Mobile App (PWA) & Excel Storage
- Open http://localhost:8000/owner on a phone or desktop browser (installable via *Add to Home Screen*) for live dispatch tonnes, sales/collections, receivables, approvals, alerts, and Excel download.
- Live Excel workbooks auto-sync on every weighment, invoice, payment, and master update to `data/excel/<TENANT>_<SITE>_QMS.xlsx` (8 formatted sheets with live summary formulas). Use the **Excel** tab to download the live workbook, download import templates, or bulk-import customers, vehicles, rates, and payments.

## Tests
`cd backend && pytest` — 24 tests: two-pass/stored-tare/manual-PIN weighing, ticket numbering (FY rollover, no reuse), permissions & tenant isolation, approval flow, sync conflict rules, credit limit enforcement & overrides, GST invoicing (CGST/SGST/IGST, e-Way Bill, e-Invoice IRN/QR), FIFO payments & reversals, customer ledger & ageing, owner dashboard, and live Excel workbook sync + bulk import.
