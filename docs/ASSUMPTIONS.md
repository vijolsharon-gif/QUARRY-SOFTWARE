# Assumptions and decisions needed from you

## Assumptions made
1. **Stack:** FastAPI + SQLAlchemy 2 + Alembic. Local DB SQLite (WAL); cloud PostgreSQL. Same code/migrations for both.
2. **UI:** a no-build vanilla-JS single page served by the backend (works fully offline, no Node on the weighbridge PC). It uses big touch targets and F-keys. A React/Electron shell can be put on the same API later.
3. **Weights are integer kg**; tickets print kg and tonnes.
4. **Ticket flow supports both orders** (empty-first is the default at quarries; loaded-first per your spec). Stored tare = loaded-first, one pass.
5. **Ticket number format:** `T-<SITE>-<FY>/<6-digit seq>` e.g. `T-QRY1-2026-27/000001`; FY runs Apr–Mar; unique per site; cancelled numbers are never reused. Two weighbridge PCs at one site must use different `ticket.prefix` settings (counters are device-local).
6. **Weights are never editable** (not even via approval). Corrections can change customer, material, driver, destination, stockyard, vehicle, remarks. Wrong weight = cancel + re-weigh.
7. A user **cannot approve their own request** unless they are Owner.
8. **Stored tare** auto-refreshes when a fresh empty weighing differs by ≥100 kg or the stored value is expired (default 30 days, setting `tare.expiry_days`).
9. **Sync:** local → cloud push of queued changes (masters: server wins; tickets/logs: append-only, status moves forward only); cloud → local pull of masters. Tenants, sites, roles and permissions use deterministic ids so a cloud and a local install provision identically (`python -m app.seed --code X ...` on both). The local app authenticates to the cloud with a long-lived token of a user holding `sync.manage` (set `QMS_CLOUD_TOKEN`). Photos upload with their tickets.
10. **Row-level isolation** is enforced in the application layer on every query (tenant_id + site_id). Optional: add PostgreSQL RLS policies in the cloud DB as a second layer.
11. Sample **HSN codes / 5% GST** in seed data are placeholders — confirm with your CA before Phase 2 billing.
12. Camera/indicator drivers are verified with simulators only; real hardware needs a test on your indicator (`generic`, `essae`, `toledo` parsers included — send me 20 raw lines from your indicator if it doesn't parse).

## Decisions I need from you
- Which **weight indicator model(s)** and cameras (USB or RTSP IP) are used? Which printer: thermal 80 mm, dot-matrix, or both?
- **Empty-first or loaded-first** as the default at your sites?
- Should an **Owner be allowed to approve their own** correction requests (current behaviour) in single-person sites?
- Will the weighbridge PC be **Windows** (recommended; run without Docker for COM-port access) or Linux?
- Cloud hosting choice (AWS Mumbai / Azure / DigitalOcean) and the domain for QR verification links (`QMS_PUBLIC_BASE_URL`).
- Tamil wording review of `i18n/ta.json` by a native operator.
- **Not yet built from Phase 1 wishlist:** ANPR (Phase 5), WhatsApp/SMS (Phase 2), full anti-fraud engine beyond the alerts listed, encrypted *cloud* backup upload (script encrypts locally; upload target pending your choice).
