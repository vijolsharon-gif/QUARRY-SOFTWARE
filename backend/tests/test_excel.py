import io
import os
from datetime import date

from openpyxl import Workbook, load_workbook

from conftest import weigh


def test_live_excel_workbook_auto_synced(client, H, sim, ids):
    w = weigh(client, H, sim, ids, "TN76XY9012", 7500, 17500)
    inv = client.post("/api/invoices", headers=H["accountant"], json={
        "customer_id": ids["cust"], "weighment_ids": [w["id"]],
    }).json()
    pay = client.post("/api/payments", headers=H["accountant"], json={
        "customer_id": ids["cust"], "amount": 4000, "mode": "cash", "reference": "CASH-XLS",
    }).json()

    st = client.get("/api/excel/status", headers=H["accountant"])
    assert st.status_code == 200
    info = st.json()
    assert os.path.exists(info["path"])
    assert info["counts"]["weighments"] >= 1
    assert info["counts"]["invoices"] >= 1
    assert info["counts"]["payments"] >= 1

    dl = client.get("/api/excel/workbook", headers=H["accountant"])
    assert dl.status_code == 200
    wb = load_workbook(io.BytesIO(dl.content), data_only=False)
    assert set(wb.sheetnames) >= {
        "Summary", "Weighments", "Invoices", "Invoice Items",
        "Payments", "Customer Ledger", "Quotations & Challans", "Masters & Rates",
    }
    w_tickets = [row[0] for row in wb["Weighments"].iter_rows(min_row=2, values_only=True)]
    i_nos = [row[0] for row in wb["Invoices"].iter_rows(min_row=2, values_only=True)]
    p_nos = [row[0] for row in wb["Payments"].iter_rows(min_row=2, values_only=True)]
    assert w["ticket_no"] in w_tickets
    assert inv["invoice_no"] in i_nos
    assert pay["receipt_no"] in p_nos


def test_excel_templates_and_bulk_import(client, H, sim, ids):
    # Template download works
    tpl = client.get("/api/excel/template/customers", headers=H["accountant"])
    assert tpl.status_code == 200

    # Import customers (1 valid, 1 invalid GSTIN)
    wb = Workbook()
    ws = wb.active
    ws.append(["name", "phone", "gstin", "address", "type", "credit_limit", "credit_days"])
    ws.append(["Excel Imported Infra", "9840055555", "33AAACE1234F1Z2", "Salem", "credit", 150000, 30])
    ws.append(["Bad GSTIN Co", "9840055556", "INVALID", "Salem", "credit", 1000, 10])
    buf = io.BytesIO(); wb.save(buf)

    res = client.post(
        "/api/excel/import/customers",
        headers=H["accountant"],
        files={"file": ("cust.xlsx", buf.getvalue(),
                        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert res.status_code == 200, res.text
    j = res.json()
    assert j["imported"] == 1 and len(j["errors"]) == 1

    # Import rates from Excel
    wb_r = Workbook(); ws_r = wb_r.active
    ws_r.append(["rate_card_name", "customer_name", "material_code", "rate", "effective_from", "effective_to"])
    ws_r.append(["Excel Special", "Excel Imported Infra", "20MM", 875, date.today().isoformat(), ""])
    buf_r = io.BytesIO(); wb_r.save(buf_r)
    res_r = client.post(
        "/api/excel/import/rates",
        headers=H["accountant"],
        files={"file": ("rates.xlsx", buf_r.getvalue(),
                        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert res_r.status_code == 200 and res_r.json()["imported"] == 1

    cust_id = next(c["id"] for c in client.get("/api/customers", headers=H["accountant"]).json()
                   if c["name"] == "Excel Imported Infra")
    lk = client.get(f"/api/rates/lookup?material_id={ids['mat']['20MM']}&customer_id={cust_id}",
                    headers=H["accountant"]).json()
    assert lk["rate"] == 875.0 and lk["scope"] == "customer"

    # Import payment from Excel
    w = weigh(client, H, sim, ids, "TN72AB1234", 8000, 12000, customer_id=cust_id)  # 4t @ 875 + 5% = 3675
    inv = client.post("/api/invoices", headers=H["accountant"], json={
        "customer_id": cust_id, "weighment_ids": [w["id"]],
    }).json()
    assert inv["grand_total"] == 3675.0

    wb_p = Workbook(); ws_p = wb_p.active
    ws_p.append(["customer_name", "payment_date", "amount", "mode", "reference", "remarks"])
    ws_p.append(["Excel Imported Infra", date.today().isoformat(), 3675, "upi", "XLS-UPI-99", "Full settle"])
    buf_p = io.BytesIO(); wb_p.save(buf_p)
    res_p = client.post(
        "/api/excel/import/payments",
        headers=H["accountant"],
        files={"file": ("pay.xlsx", buf_p.getvalue(),
                        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert res_p.status_code == 200 and res_p.json()["imported"] == 1
    inv_after = client.get(f"/api/invoices/{inv['id']}", headers=H["accountant"]).json()
    assert inv_after["status"] == "paid" and inv_after["balance_amount"] == 0.0


def test_excel_image_import_and_owner_summary(client, H):
    from PIL import Image
    img = Image.new("RGB", (200, 80), (255, 255, 255))
    ibuf = io.BytesIO(); img.save(ibuf, "PNG")
    res = client.post(
        "/api/excel/import-image",
        headers=H["accountant"],
        files={"file": ("sheet.png", ibuf.getvalue(), "image/png")},
        data={"hint_text": "name | phone | type | credit_limit\nPhoto Infra | 9840088888 | credit | 100000"},
    )
    assert res.status_code == 200, res.text
    j = res.json()
    assert j["kind"] == "customers" and j["imported"] == 1
    assert "Customer Master Sheet" in j["summary_en"]
    assert "வாடிக்கையாளர்" in j["summary_ta"]
