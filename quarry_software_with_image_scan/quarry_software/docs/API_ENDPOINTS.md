# API endpoints (Phase 1 - Phase 3)

Live, interactive docs: `/docs` (Swagger) and `/redoc`. All `/api/*` routes need `Authorization: Bearer <token>` except login and i18n.
Owner Mobile PWA: `/owner` (installable web app).

| Method | Path | Summary |
|---|---|---|
| POST | `/api/auth/login` | Login |
| GET | `/api/auth/me` | Me |
| GET | `/api/corrections` | List Corrections |
| POST | `/api/corrections/{rid}/approve` | Approve |
| POST | `/api/corrections/{rid}/reject` | Reject |
| GET | `/api/customers` | List Customers |
| POST | `/api/customers` | Create Customers |
| GET | `/api/customers/{rid}` | Get Customers |
| PATCH | `/api/customers/{rid}` | Update Customers |
| GET | `/api/customers/{cid}/credit` | Customer Credit Exposure |
| GET | `/api/customers/{cid}/ledger` | Customer Ledger Statement |
| GET | `/api/quotations` | List Quotations |
| POST | `/api/quotations` | Create Quotation |
| GET | `/api/quotations/{qid}` | Get Quotation |
| POST | `/api/quotations/{qid}/status` | Update Quotation Status |
| GET | `/api/challans` | List Delivery Challans |
| POST | `/api/challans` | Create Delivery Challan |
| POST | `/api/challans/{cid}/cancel` | Cancel Delivery Challan |
| GET | `/api/invoices` | List GST Invoices |
| POST | `/api/invoices` | Create GST Invoice (from weighments/challans/items) |
| GET | `/api/invoices/{iid}` | Get Invoice Detail |
| GET | `/api/invoices/{iid}/print` | Print GST Invoice (HTML or PDF) |
| POST | `/api/invoices/{iid}/eway-bill` | Attach e-Way Bill |
| POST | `/api/invoices/{iid}/einvoice` | Generate e-Invoice IRN & QR |
| POST | `/api/invoices/{iid}/cancel` | Cancel Invoice & Release Tickets |
| GET | `/api/payments` | List Payments |
| POST | `/api/payments` | Record Payment (FIFO or explicit allocation) |
| GET | `/api/payments/{pid}` | Get Payment Detail |
| GET | `/api/payments/{pid}/print` | Print Payment Receipt |
| POST | `/api/payments/{pid}/cancel` | Cancel Payment & Reverse Allocations |
| GET | `/api/notifications` | List WhatsApp/SMS Logs |
| POST | `/api/notifications/send` | Send WhatsApp/SMS (ticket/invoice/payment/reminder) |
| GET | `/api/excel/status` | Live Excel Workbook Sync Status |
| POST | `/api/excel/sync` | Rebuild / Sync Live Excel Workbook |
| GET | `/api/excel/workbook` | Download Live Excel Workbook (.xlsx) |
| GET | `/api/excel/template/{kind}` | Download Excel Import Template (customers/vehicles/rates/payments) |
| POST | `/api/excel/import/{kind}` | Bulk Import Data from Excel (.xlsx) |
| GET | `/api/dashboard/owner` | Owner Mobile/Web Dashboard KPIs |
| GET | `/api/stock/summary` | Current Stock by Material & Stockyard |
| GET | `/api/stock/ledger` | Stock Ledger Transactions |
| POST | `/api/stock/opening` | Record Opening Stock |
| POST | `/api/stock/transfer` | Transfer Stock Between Stockyards |
| GET | `/api/stock/adjustments` | List Stock Adjustments |
| POST | `/api/stock/adjustments` | Request Stock Adjustment |
| POST | `/api/stock/adjustments/{aid}/approve` | Approve Stock Adjustment |
| POST | `/api/stock/adjustments/{aid}/reject` | Reject Stock Adjustment |
| GET | `/api/stock/reconciliation` | Daily Stock Reconciliation (JSON/XLSX) |
| GET | `/api/production` | List Crusher Production Entries |
| POST | `/api/production` | Record Shift Production & Auto-Add Stock |
| POST | `/api/production/{pid}/cancel` | Cancel Production Entry |
| GET | `/api/downtime` | List Downtime Logs |
| POST | `/api/downtime` | Log Crusher/Equipment Downtime |
| GET | `/api/electricity` | List EB Readings & Units/Tonne |
| POST | `/api/electricity` | Record Electricity Meter Reading |
| GET | `/api/equipment` | List Equipment |
| POST | `/api/equipment` | Create Equipment |
| PATCH | `/api/equipment/{eid}` | Update Equipment |
| GET | `/api/fuel/tanks` | List Fuel Tanks |
| POST | `/api/fuel/tanks` | Create Fuel Tank |
| GET | `/api/fuel/purchases` | List Fuel Purchases |
| POST | `/api/fuel/purchases` | Record Fuel Purchase |
| POST | `/api/fuel/purchases/{pid}/cancel` | Cancel Fuel Purchase |
| GET | `/api/fuel/issues` | List Fuel Issues |
| POST | `/api/fuel/issues` | Issue Fuel (with Efficiency & Abnormal Check) |
| POST | `/api/fuel/issues/{iid}/cancel` | Cancel Fuel Issue |
| GET | `/api/fuel/efficiency` | Fuel Efficiency Report (JSON/XLSX) |
| GET | `/api/destinations` | List Destinations |
| POST | `/api/destinations` | Create Destinations |
| GET | `/api/destinations/{rid}` | Get Destinations |
| PATCH | `/api/destinations/{rid}` | Update Destinations |
| GET | `/api/drivers` | List Drivers |
| POST | `/api/drivers` | Create Drivers |
| GET | `/api/drivers/{rid}` | Get Drivers |
| PATCH | `/api/drivers/{rid}` | Update Drivers |
| GET | `/api/i18n/{lang}` | I18N |
| GET | `/api/materials` | List Materials |
| POST | `/api/materials` | Create Materials |
| GET | `/api/materials/{rid}` | Get Materials |
| PATCH | `/api/materials/{rid}` | Update Materials |
| POST | `/api/rate-cards` | Create Rate Card |
| GET | `/api/rate-cards` | List Rate Cards |
| GET | `/api/rates/lookup` | Rate Lookup |
| GET | `/api/reports/alerts` | Alerts (incl. Credit Overrides) |
| GET | `/api/reports/audit-log` | Audit Log |
| GET | `/api/reports/daily-dispatch` | Daily Dispatch (JSON/XLSX/PDF) |
| GET | `/api/reports/outstanding` | Outstanding & Ageing (JSON/XLSX/PDF) |
| GET | `/api/reports/customer-ledger` | Customer Ledger Export (JSON/XLSX/PDF) |
| GET | `/api/reports/sales` | Sales Register (JSON/XLSX) |
| GET | `/api/scale/reading` | Reading |
| POST | `/api/scale/simulator` | Set Simulator |
| GET | `/api/settings` | List Settings |
| PUT | `/api/settings` | Put Setting |
| GET | `/api/stockyards` | List Stockyards |
| POST | `/api/stockyards` | Create Stockyards |
| GET | `/api/stockyards/{rid}` | Get Stockyards |
| PATCH | `/api/stockyards/{rid}` | Update Stockyards |
| POST | `/api/sync/photo` | Photo |
| GET | `/api/sync/pull` | Pull |
| POST | `/api/sync/push` | Push |
| POST | `/api/sync/run` | Run |
| GET | `/api/sync/status` | Status |
| GET | `/api/users` | List Users |
| POST | `/api/users` | Create User |
| PATCH | `/api/users/{user_id}` | Update User |
| GET | `/api/vehicles` | List Vehicles |
| POST | `/api/vehicles` | Create Vehicles |
| GET | `/api/vehicles/lookup/{number}` | Vehicle Lookup |
| GET | `/api/vehicles/{rid}` | Get Vehicles |
| PATCH | `/api/vehicles/{rid}` | Update Vehicles |
| POST | `/api/weighments` | Create Weighment (with Credit Check) |
| GET | `/api/weighments` | List Weighments |
| GET | `/api/weighments/{wid}` | Weighment Detail |
| POST | `/api/weighments/{wid}/cancel` | Cancel Direct |
| POST | `/api/weighments/{wid}/corrections` | Request Correction |
| GET | `/api/weighments/{wid}/photos/{pid}/file` | Photo File |
| POST | `/api/weighments/{wid}/print` | Print Ticket |
| POST | `/api/weighments/{wid}/second-weight` | Second Weight (with Credit Check) |
| GET | `/api/weighments/{wid}/ticket` | Ticket Preview |
| GET | `/health` | Health |
| GET | `/verify/{ticket_id}` | Verify |
| GET | `/owner` | Owner Mobile PWA |
