from conftest import weigh


def test_credit_limit_blocks_and_manager_override_logs(client, H, sim, ids):
    c = client.post("/api/customers", headers=H["manager"], json={
        "name": "Tight Credit Co", "phone": "9840099999", "type": "credit",
        "credit_limit": 5000, "credit_days": 15,
    })
    assert c.status_code == 201, c.text
    cid = c.json()["id"]

    # 10 tonnes of 20MM @ 800 + 5% GST = Rs 8,400 > Rs 5,000 limit
    sim.set(8000)
    r1 = client.post("/api/weighments", headers=H["operator"], json={
        "vehicle_number": "TN72AB1234", "customer_id": cid, "material_id": ids["mat"]["20MM"],
    })
    assert r1.status_code == 201
    wid = r1.json()["id"]

    sim.set(18000)
    blocked = client.post(f"/api/weighments/{wid}/second-weight", headers=H["operator"], json={})
    assert blocked.status_code == 402
    assert "Credit limit exceeded" in blocked.text

    bad_pin = client.post(f"/api/weighments/{wid}/second-weight", headers=H["operator"], json={
        "credit_override": {"reason": "urgent road work", "approver_username": "manager", "manager_pin": "0000"},
    })
    assert bad_pin.status_code == 403

    ok = client.post(f"/api/weighments/{wid}/second-weight", headers=H["operator"], json={
        "credit_override": {"reason": "owner approved on phone", "approver_username": "manager", "manager_pin": "1234"},
    })
    assert ok.status_code == 200, ok.text
    assert "credit_override" in ok.json()["flags"]
    assert ok.json()["estimated_amount"] == 8400.0

    alerts = client.get("/api/reports/alerts", headers=H["manager"]).json()
    assert any(a["type"] == "credit_override" and a["ticket_no"] == ok.json()["ticket_no"] for a in alerts)


def test_gst_invoice_intra_inter_and_double_billing_blocked(client, H, sim, ids):
    w = weigh(client, H, sim, ids, "TN72CD5678", 9000, 19000)  # 10 t of 20MM
    inv_res = client.post("/api/invoices", headers=H["accountant"], json={
        "customer_id": ids["cust"], "weighment_ids": [w["id"]],
    })
    assert inv_res.status_code == 201, inv_res.text
    inv = inv_res.json()
    assert inv["supply_type"] == "intra"
    assert inv["subtotal"] == 8000.0
    assert inv["cgst_total"] == 200.0 and inv["sgst_total"] == 200.0 and inv["igst_total"] == 0.0
    assert inv["grand_total"] == 8400.0
    assert inv["balance_amount"] == 8400.0

    # Double-billing the same weighment must be rejected
    dup = client.post("/api/invoices", headers=H["accountant"], json={
        "customer_id": ids["cust"], "weighment_ids": [w["id"]],
    })
    assert dup.status_code == 409

    # e-Way Bill & e-Invoice IRN/QR + PDF
    ewb = client.post(f"/api/invoices/{inv['id']}/eway-bill", headers=H["accountant"],
                      json={"eway_bill_no": "331001234567"})
    assert ewb.status_code == 200 and ewb.json()["eway_bill_no"] == "331001234567"

    irn = client.post(f"/api/invoices/{inv['id']}/einvoice", headers=H["accountant"])
    assert irn.status_code == 200 and len(irn.json()["irn"]) == 64

    pdf = client.get(f"/api/invoices/{inv['id']}/print?format=pdf", headers=H["accountant"])
    assert pdf.status_code == 200 and pdf.content[:4] == b"%PDF"

    # Inter-state customer (Karnataka 29 GSTIN -> IGST)
    ka = client.post("/api/customers", headers=H["manager"], json={
        "name": "Bangalore Infra", "gstin": "29AAACB1234E1Z5", "type": "credit", "credit_limit": 500000,
    }).json()
    w2 = weigh(client, H, sim, ids, "TN76XY9012", 7000, 17000, customer_id=ka["id"])
    inv2 = client.post("/api/invoices", headers=H["accountant"], json={
        "customer_id": ka["id"], "weighment_ids": [w2["id"]],
    }).json()
    assert inv2["supply_type"] == "inter"
    assert inv2["igst_total"] == 400.0 and inv2["cgst_total"] == 0.0 and inv2["sgst_total"] == 0.0


def test_payment_allocation_ledger_and_cancel_reversal(client, H, sim, ids):
    c = client.post("/api/customers", headers=H["manager"], json={
        "name": "Ledger Test Traders", "phone": "9840077777", "type": "credit", "credit_limit": 200000,
    }).json()
    w = weigh(client, H, sim, ids, "TN72AB1234", 8000, 18000, customer_id=c["id"])
    inv = client.post("/api/invoices", headers=H["accountant"], json={
        "customer_id": c["id"], "weighment_ids": [w["id"]],
    }).json()
    assert inv["grand_total"] == 8400.0

    p1 = client.post("/api/payments", headers=H["accountant"], json={
        "customer_id": c["id"], "amount": 3000, "mode": "upi", "reference": "UPI-101",
    })
    assert p1.status_code == 201, p1.text
    inv_after = client.get(f"/api/invoices/{inv['id']}", headers=H["accountant"]).json()
    assert inv_after["status"] == "partial" and inv_after["balance_amount"] == 5400.0

    p2 = client.post("/api/payments", headers=H["accountant"], json={
        "customer_id": c["id"], "amount": 5400, "mode": "bank", "reference": "NEFT-202",
    }).json()
    inv_paid = client.get(f"/api/invoices/{inv['id']}", headers=H["accountant"]).json()
    assert inv_paid["status"] == "paid" and inv_paid["balance_amount"] == 0.0

    # Operator/accountant cannot cancel payment; manager can
    assert client.post(f"/api/payments/{p2['id']}/cancel", headers=H["accountant"],
                       json={"reason": "bounced"}).status_code == 403
    assert client.post(f"/api/payments/{p2['id']}/cancel", headers=H["manager"],
                       json={"reason": "NEFT returned"}).status_code == 200
    inv_rev = client.get(f"/api/invoices/{inv['id']}", headers=H["accountant"]).json()
    assert inv_rev["status"] == "partial" and inv_rev["balance_amount"] == 5400.0

    # Ledger & outstanding exports
    ldg = client.get(f"/api/customers/{c['id']}/ledger", headers=H["accountant"]).json()
    assert ldg["closing_balance"] == 5400.0
    assert client.get(f"/api/reports/customer-ledger?customer_id={c['id']}&format=pdf",
                      headers=H["accountant"]).content[:4] == b"%PDF"
    assert client.get("/api/reports/outstanding?format=xlsx", headers=H["accountant"]).status_code == 200
    assert client.get("/api/reports/sales?format=xlsx", headers=H["accountant"]).status_code == 200

    # Cancel invoice -> releases weighment and reverses remaining p1 allocation
    assert client.post(f"/api/invoices/{inv['id']}/cancel", headers=H["manager"],
                       json={"reason": "wrong billing date"}).status_code == 200
    w_after = client.get(f"/api/weighments/{w['id']}", headers=H["accountant"]).json()
    assert w_after["invoice_id"] is None
    p1_after = client.get(f"/api/payments/{p1.json()['id']}", headers=H["accountant"]).json()
    assert p1_after["unallocated_amount"] == 3000.0


def test_quotations_challans_notifications_and_owner_mobile(client, H, sim, ids):
    q = client.post("/api/quotations", headers=H["accountant"], json={
        "customer_id": ids["cust"],
        "items": [{"material_id": ids["mat"]["20MM"], "qty_tonnes": 25}],
    })
    assert q.status_code == 201 and q.json()["grand_total"] == 21000.0
    assert client.post(f"/api/quotations/{q.json()['id']}/status", headers=H["accountant"],
                       json={"status": "accepted"}).status_code == 200

    w = weigh(client, H, sim, ids, "TN72CD5678", 9000, 19000)
    dc = client.post("/api/challans", headers=H["accountant"], json={
        "customer_id": ids["cust"], "weighment_id": w["id"],
    })
    assert dc.status_code == 201 and dc.json()["qty_tonnes"] == 10.0
    inv = client.post("/api/invoices", headers=H["accountant"], json={
        "customer_id": ids["cust"], "challan_ids": [dc.json()["id"]],
    })
    assert inv.status_code == 201 and inv.json()["grand_total"] == 8400.0

    wa = client.post("/api/notifications/send", headers=H["accountant"], json={
        "channel": "whatsapp", "entity_type": "invoice", "entity_id": inv.json()["id"],
    })
    assert wa.status_code == 201 and wa.json()["status"] == "sent"

    dash = client.get("/api/dashboard/owner", headers=H["owner"])
    assert dash.status_code == 200
    d = dash.json()
    assert d["dispatch"]["trips"] >= 1 and d["billing"]["billed_today"] >= 8400.0
    assert len(d["trend_7d"]) == 7
    assert client.get("/owner").status_code == 200
    assert client.get("/assets/manifest.json").status_code == 200
