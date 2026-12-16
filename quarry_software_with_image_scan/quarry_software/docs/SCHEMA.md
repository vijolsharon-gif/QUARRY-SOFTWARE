# Database schema (Phase 1 - Phase 3)

Authoritative source: `backend/app/models.py` and the migrations `0001_phase1_initial_schema.py`, `0002_phase2_billing_and_excel.py`, `0003_phase3_stock_production_fuel.py`
(PostgreSQL-compatible; verified on SQLite). Ids are UUID strings, weights are integer **kg**, timestamps are UTC.

## ER description
```
tenants 1─* sites 1─* (every business table: tenant_id + site_id)
tenants 1─* users *─* roles  (via user_roles)      roles *─* permissions (via role_permissions)
customers 1─* rate_cards 1─* rate_card_items *─1 materials
vehicles / drivers / customers / materials / destinations / stockyards 1─* weighments
weighments 1─* weighment_photos            (stage gross|tare, camera front|rear)
weighments 1─* ticket_correction_requests  (correction | cancel; pending → approved|rejected)
weighments 1─* ticket_print_log            (copy_no, reprint_reason)
customers 1─* quotations 1─* quotation_items *─1 materials
customers 1─* delivery_challans (*─0..1 weighments)
customers 1─* invoices 1─* invoice_items (*─0..1 weighments, *─0..1 delivery_challans)
customers 1─* payments 1─* payment_allocations *─1 invoices
notification_logs (whatsapp | sms delivery audit)
number_series: unique (site, series, financial_year) → sequential ticket, quotation, challan, invoice, receipt numbers
audit_logs: append-only, every create/update/cancel/print/PIN failure (old_value/new_value JSON)
sync_queue: one row per changed record; devices, attachments, settings
```
Common columns on every business row: `id, tenant_id, site_id, created_at, updated_at, created_by, device_id, sync_status`.

## Key constraints and indexes
- `weighments`: unique (site_id, ticket_no); indexes (site_id, completed_at), (site_id, created_at), vehicle_id, customer_id, material_id, invoice_id, status
- `invoices`: unique (site_id, invoice_no); indexes (site_id, invoice_date), (customer_id, status), due_date, status
- `payments`: unique (site_id, receipt_no); indexes (site_id, payment_date), customer_id, status
- `quotations`: unique (site_id, quote_no); `delivery_challans`: unique (site_id, challan_no)
- `vehicles`: unique (tenant_id, number) — numbers normalised (`TN 72 AB 1234` → `TN72AB1234`)
- `materials`: unique (tenant_id, code); `users`: unique (tenant_id, username)
- `number_series`: unique (site_id, series, fy); incremented atomically (`UPDATE … RETURNING`)
- `audit_logs`: indexes (table_name, record_id), action, timestamp, user_id
- No DELETE endpoints exist; "removal" = `status = inactive`. Cancelled tickets/invoices/payments keep their number forever.

## Tables in Phase 1 + Phase 2
Core: tenants, sites, users, roles, permissions, role_permissions, user_roles, audit_logs, settings, number_series, sync_queue, devices, attachments
Masters: customers, vehicles, drivers, materials, rate_cards, rate_card_items, destinations, stockyards
Weighbridge: weighments, weighment_photos, ticket_correction_requests, ticket_print_log
Sales & Billing (Phase 2): quotations, quotation_items, delivery_challans, invoices, invoice_items, payments, payment_allocations, notification_logs
Stock, Production & Fuel (Phase 3): equipment, stock_ledger, production_entries, production_outputs, downtime_logs, electricity_readings, stock_adjustments, fuel_tanks, fuel_purchases, fuel_issues
(Deferred by the phase plan: maintenance/payroll/accounts in Phase 4, compliance/Tally/ANPR in Phase 5.)
