import io
from datetime import date, datetime, timedelta

from openpyxl import load_workbook

from conftest import weigh


def test_production_stock_dispatch_and_reconciliation(client, H, sim, ids):
    yards = client.get("/api/stockyards", headers=H["supervisor"]).json()
    yard_id = yards[0]["id"]

    # Record production: 100 t raw -> 55 t 20MM + 25 t DUST (80% yield)
    prod = client.post("/api/production", headers=H["supervisor"], json={
        "stockyard_id": yard_id,
        "shift": "day",
        "raw_material_fed_tonnes": 100,
        "crusher_run_hours": 8,
        "outputs": [
            {"material_id": ids["mat"]["20MM"], "qty_tonnes": 55},
            {"material_id": ids["mat"]["DUST"], "qty_tonnes": 25},
        ],
    })
    assert prod.status_code == 201, prod.text
    assert prod.json()["total_output_tonnes"] == 80.0 and prod.json()["yield_pct"] == 80.0

    # Weigh 10 tonnes of 20MM -> automatically deducts 10 t from stock_ledger
    before = next(r["balance_tonnes"] for r in client.get("/api/stock/summary", headers=H["supervisor"]).json()
                  if r["material_id"] == ids["mat"]["20MM"])
    w = weigh(client, H, sim, ids, "TN72AB1234", 8000, 18000)
    after = next(r["balance_tonnes"] for r in client.get("/api/stock/summary", headers=H["supervisor"]).json()
                 if r["material_id"] == ids["mat"]["20MM"])
    assert round(before - after, 3) == 10.0

    # Cancel weighment -> restores 10 t back to stock_ledger
    assert client.post(f"/api/weighments/{w['id']}/cancel", headers=H["manager"],
                       json={"reason": "wrong grade"}).status_code == 200
    restored = next(r["balance_tonnes"] for r in client.get("/api/stock/summary", headers=H["supervisor"]).json()
                    if r["material_id"] == ids["mat"]["20MM"])
    assert round(restored, 3) == round(before, 3)

    # Stock adjustment requires manager approval; supervisor cannot approve own
    adj = client.post("/api/stock/adjustments", headers=H["supervisor"], json={
        "material_id": ids["mat"]["20MM"], "stockyard_id": yard_id,
        "qty_diff_tonnes": -5.0, "reason": "physical survey variance",
    })
    assert adj.status_code == 201
    assert client.post(f"/api/stock/adjustments/{adj.json()['id']}/approve",
                       headers=H["supervisor"], json={}).status_code == 403
    assert client.post(f"/api/stock/adjustments/{adj.json()['id']}/approve",
                       headers=H["manager"], json={"note": "verified"}).status_code == 200

    # Reconciliation & Excel export
    rec = client.get("/api/stock/reconciliation", headers=H["supervisor"])
    assert rec.status_code == 200
    assert any(m["material_code"] == "20MM" and m["production"] >= 55.0 for m in rec.json()["materials"])
    assert client.get("/api/stock/reconciliation?format=xlsx", headers=H["supervisor"]).status_code == 200


def test_downtime_and_electricity_per_tonne(client, H):
    eqs = client.get("/api/equipment", headers=H["supervisor"]).json()
    assert eqs
    now = datetime.now().replace(microsecond=0)
    dt = client.post("/api/downtime", headers=H["supervisor"], json={
        "equipment_id": eqs[0]["id"],
        "start_time": (now - timedelta(minutes=45)).isoformat(),
        "end_time": now.isoformat(),
        "reason": "power",
    })
    assert dt.status_code == 201 and dt.json()["duration_minutes"] == 45

    eb1 = client.post("/api/electricity", headers=H["supervisor"], json={"meter_reading": 1000})
    assert eb1.status_code == 201 and eb1.json()["units_consumed"] == 0
    eb2 = client.post("/api/electricity", headers=H["supervisor"], json={"meter_reading": 1240})
    assert eb2.status_code == 201 and eb2.json()["units_consumed"] == 240.0
    rows = client.get("/api/electricity", headers=H["supervisor"]).json()
    assert rows[0]["units_per_tonne"] is not None


def test_fuel_tanks_purchases_issues_abnormal_alerts_and_excel(client, H, ids):
    tanks = client.get("/api/fuel/tanks", headers=H["store"]).json()
    tank_id = tanks[0]["id"]
    start_stk = tanks[0]["current_stock_litres"]

    pur = client.post("/api/fuel/purchases", headers=H["store"], json={
        "tank_id": tank_id, "supplier_name": "IOCL", "invoice_no": "IOC-1",
        "litres": 500, "rate_per_litre": 94.5,
    })
    assert pur.status_code == 201 and pur.json()["tank_stock_litres"] == start_stk + 500

    # Issue diesel to equipment EX-01 (normal_lph=16, hour_meter=2500)
    eqs = client.get("/api/equipment", headers=H["store"]).json()
    ex = next(e for e in eqs if e["code"] == "EX-01")
    # 10 hours run, 280 L -> 28 L/hr (> 16 * 1.35 = 21.6 L/hr) -> flagged abnormal!
    iss = client.post("/api/fuel/issues", headers=H["store"], json={
        "tank_id": tank_id, "equipment_id": ex["id"], "litres": 280, "meter_reading": 2510,
    })
    assert iss.status_code == 201, iss.text
    j = iss.json()
    assert j["efficiency_value"] == 28.0 and j["efficiency_unit"] == "L/hr"
    assert j["is_abnormal"] is True

    # Alert surfaced in anti-fraud alerts
    alerts = client.get("/api/reports/alerts", headers=H["manager"]).json()
    assert any(a["type"] == "fuel_abnormal" for a in alerts)

    # Fuel efficiency & Excel workbook sheets
    eff = client.get("/api/fuel/efficiency", headers=H["store"]).json()
    assert any(e["name"] == "Hitachi EX200 Excavator" and e["abnormal_count"] >= 1 for e in eff["equipment"])
    assert client.get("/api/fuel/efficiency?format=xlsx", headers=H["store"]).status_code == 200

    dl = client.get("/api/excel/workbook", headers=H["accountant"])
    wb = load_workbook(io.BytesIO(dl.content), data_only=False)
    assert {"Stock Summary", "Production", "Fuel Log"} <= set(wb.sheetnames)
