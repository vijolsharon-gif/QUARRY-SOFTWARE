# Weighbridge operator guide (1 page)

**Sign in** with company code, your username and password. Choose English / தமிழ் at the top.

## Weigh a truck (target < 60 s)
1. **F1** → type or pick the vehicle number. (Unknown vehicle? Masters → Vehicle → Add.)
2. Choose material, customer, driver, destination. Choose **Empty (tare)** if the truck is arriving empty, **Loaded (gross)** if loaded.
3. Wait for the green **STABLE** badge, then press **F2**. Weight and 4 camera photos (front/rear) are captured automatically.
4. After loading, press **F4** (or tap *Capture 2nd weight*). The net weight appears and the ticket prints.
5. **Regular trucks:** tick *Use stored tare* — weigh loaded once (**F2**); the ticket completes immediately. Stored tare expires after 30 days.

## Rules you must know
- You **cannot edit or delete** a ticket. Wrong customer/material? Tickets → **Request correction**; a manager approves.
- Weights can never be edited. A wrong weight means: manager cancels the ticket and you weigh again (new ticket number).
- **Manual weight** is only for a broken indicator: tick *Manual weight*, enter kg + reason, and the **manager types the PIN**. It is flagged on the ticket and in alerts.
- **Reprint** (F9) needs a reason; the copy is marked "DUPLICATE COPY".
- If the indicator shows MOTION, wait. If it shows "No data", check the cable and tell the supervisor.

## Managers
Approvals tab → approve / reject requests. Reports → Daily dispatch (Excel/PDF). Alerts → manual weights, cancellations, credit overrides, zero-value, busy vehicles.

## Phase 2: Billing, Payments, Credit Control & Live Excel
- **Credit limits:** Selecting a credit customer at the weighbridge displays their live exposure. Exceeding the limit blocks dispatch unless a Manager/Owner enters their PIN under *Credit limit override* (audited and flagged).
- **GST Billing:** Billing tab → select a customer → tick completed unbilled weighments → **Generate GST invoice** (CGST+SGST for intra-state TN, IGST for inter-state). Print A4 HTML/PDF, attach e-Way Bill, generate e-Invoice IRN/QR, or send via WhatsApp.
- **Payments & Ledger:** Payments tab → record Cash / UPI / Cheque / Bank receipts (auto-allocated FIFO to oldest unpaid invoices). View Customer Ledger and Outstanding Ageing (0–30 / 31–60 / 61–90 / 90+ days) and export to Excel or PDF.
- **Live Excel Workbook Integration:** Every weighment, invoice, payment, and master change is automatically written to `<data_dir>/excel/<TENANT>_<SITE>_QMS.xlsx` across 8 formatted sheets (`Summary`, `Weighments`, `Invoices`, `Invoice Items`, `Payments`, `Customer Ledger`, `Quotations & Challans`, `Masters & Rates`). Use the **Excel** tab to download the live workbook, download import templates, or bulk-import Customers, Vehicles, Rates, and Payments from `.xlsx`.
- **Owner Mobile App:** Open `/owner` on a phone browser and tap *Add to Home Screen* for live dispatch tonnes, sales/collections, receivables, pending approvals, alerts, and one-tap Excel download.
