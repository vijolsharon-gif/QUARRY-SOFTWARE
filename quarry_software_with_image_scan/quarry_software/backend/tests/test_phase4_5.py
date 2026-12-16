from datetime import date, timedelta

from conftest import weigh


def test_maintenance_spares_payroll_expenses_and_profit(client, H, sim, ids):
    eqs = client.get("/api/equipment", headers=H["manager"]).json()
    eq_id = eqs[0]["id"]

    # Service schedule due alert (equipment hour_meter=1200, next_service=1100)
    sch = client.post("/api/maintenance/schedules", headers=H["manager"], json={
        "equipment_id": eq_id, "service_name": "250h Oil Service",
        "interval_hours": 250, "last_service_hours": 850,
    })
    assert sch.status_code == 201

    mt = client.post("/api/maintenance/tickets", headers=H["store"], json={
        "equipment_id": eq_id, "issue_type": "breakdown",
        "description": "Jaw plate bolt loose", "downtime_hours": 2, "labour_cost": 1500,
    })
    assert mt.status_code == 201
    sps = client.get("/api/spares", headers=H["store"]).json()
    iss = client.post("/api/spares/issues", headers=H["store"], json={
        "spare_part_id": sps[0]["id"], "equipment_id": eq_id,
        "maintenance_ticket_id": mt.json()["id"], "qty": 1,
    })
    assert iss.status_code == 201
    assert client.post(f"/api/maintenance/tickets/{mt.json()['id']}/close",
                       headers=H["store"]).json()["status"] == "closed"

    # Attendance, advance, payslip
    emps = client.get("/api/employees", headers=H["supervisor"]).json()
    emp_id = emps[0]["id"]
    today = date.today()
    assert client.post("/api/attendance", headers=H["supervisor"], json={
        "employee_id": emp_id, "att_date": today.isoformat(), "status": "present",
    }).status_code == 201
    assert client.post("/api/advances", headers=H["accountant"], json={
        "employee_id": emp_id, "amount": 200, "reason": "festival",
    }).status_code == 201
    ps = client.post("/api/payslips/generate", headers=H["accountant"], json={
        "employee_id": emp_id, "period_month": today.strftime("%Y-%m"),
    })
    assert ps.status_code == 201 and ps.json()["net_pay"] == 700.0

    # Expense + Profit per tonne
    cats = client.get("/api/expense-categories", headers=H["accountant"]).json()
    assert client.post("/api/expenses", headers=H["accountant"], json={
        "category_id": cats[0]["id"], "amount": 1000, "vendor_name": "EB Office",
    }).status_code == 201

    weigh(client, H, sim, ids, "TN72AB1234", 8000, 18000)
    prof = client.get("/api/reports/profit", headers=H["accountant"])
    assert prof.status_code == 200 and prof.json()["tonnes_dispatched"] > 0
    assert client.get("/api/reports/profit?format=xlsx", headers=H["accountant"]).status_code == 200


def test_compliance_permits_royalty_tally_and_anpr(client, H, sim, ids):
    perms = client.get("/api/permits", headers=H["supervisor"]).json()
    assert perms
    w = weigh(client, H, sim, ids, "TN72CD5678", 8000, 18000, permit_id=perms[0]["id"])
    assert w["royalty_amount"] == 600.0   # 10 t * Rs 60/t

    assert client.post("/api/blasting", headers=H["supervisor"], json={
        "holes_count": 20, "depth_m": 6.5, "explosive_type": "Gelatin",
        "qty_kg": 45, "blaster_name": "Raja", "licence_no": "BL-TN-001",
    }).status_code == 201
    assert client.post("/api/excavation", headers=H["supervisor"], json={
        "overburden_m3": 120, "mineral_tonnes": 350, "bench_location": "North Bench",
    }).status_code == 201

    # Tally XML export
    tally = client.get("/api/exports/tally", headers=H["accountant"])
    assert tally.status_code == 200 and b"<ENVELOPE>" in tally.content

    # ANPR recognition
    anpr = client.post("/api/anpr/recognize", headers=H["operator"], json={"hint_plate": "TN 72 AB 1234"})
    assert anpr.status_code == 200 and anpr.json()["matched"] is True

    # Alerts include licence_expiring & service_due
    alerts = client.get("/api/reports/alerts", headers=H["manager"]).json()
    assert any(a["type"] == "licence_expiring" for a in alerts)
    assert any(a["type"] == "service_due" for a in alerts)
