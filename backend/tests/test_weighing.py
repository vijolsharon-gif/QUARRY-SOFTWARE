from conftest import weigh


def test_two_pass_ticket_net_weight(client, H, sim, ids):
    w = weigh(client, H, sim, ids, "TN 72 AB 1234", 9000, 27500)   # number normalised
    assert (w["tare_weight"], w["gross_weight"], w["net_weight"]) == (9000, 27500, 18500)
    assert w["status"] == "completed" and w["weight_source"] == "auto"
    d = client.get(f"/api/weighments/{w['id']}", headers=H["operator"]).json()
    assert len(d["photos"]) == 4            # 2 cameras x 2 stages


def test_gross_below_tare_rejected_and_ticket_stays_open(client, H, sim, ids):
    sim.set(10000)
    r = client.post("/api/weighments", headers=H["operator"], json={"vehicle_number": "TN72CD5678", "first_stage": "gross"})
    sim.set(12000)  # tare higher than gross
    r2 = client.post(f"/api/weighments/{r.json()['id']}/second-weight", headers=H["operator"], json={})
    assert r2.status_code == 422
    sim.set(4000)
    assert client.post(f"/api/weighments/{r.json()['id']}/second-weight", headers=H["operator"], json={}).status_code == 200


def test_one_open_ticket_per_vehicle(client, H, sim, ids):
    sim.set(8000)
    a = client.post("/api/weighments", headers=H["operator"], json={"vehicle_number": "TN76XY9012"})
    assert a.status_code == 201
    assert client.post("/api/weighments", headers=H["operator"], json={"vehicle_number": "TN76XY9012"}).status_code == 409
    sim.set(20000)
    client.post(f"/api/weighments/{a.json()['id']}/second-weight", headers=H["operator"], json={})


def test_stored_tare_single_pass_and_expiry(client, H, sim, ids):
    weigh(client, H, sim, ids, "TN72AB1234", 9000, 25000)   # learns tare 9000
    sim.set(26000)
    r = client.post("/api/weighments", headers=H["operator"], json={
        "vehicle_number": "TN72AB1234", "first_stage": "gross", "use_stored_tare": True})
    assert r.status_code == 201, r.text
    j = r.json()
    assert j["status"] == "completed" and j["tare_source"] == "stored" and j["net_weight"] == 26000 - 9000
    # expire the tare
    from datetime import timedelta
    from app.db import SessionLocal
    from app.models import Vehicle, utcnow
    with SessionLocal() as s:
        v = s.get(Vehicle, ids["veh"]["TN72AB1234"])
        v.tare_updated_at = utcnow() - timedelta(days=45)
        s.commit()
    r = client.post("/api/weighments", headers=H["operator"], json={
        "vehicle_number": "TN72AB1234", "first_stage": "gross", "use_stored_tare": True})
    assert r.status_code == 422 and "expired" in r.text


def test_manual_weight_needs_manager_pin_and_is_flagged(client, H, sim, ids):
    man = {"weight": 7000, "reason": "indicator display fault", "approver_username": "manager", "manager_pin": "0000"}
    r = client.post("/api/weighments", headers=H["operator"], json={"vehicle_number": "TN72CD5678", "manual": man})
    assert r.status_code == 403
    man["manager_pin"] = "1234"
    r = client.post("/api/weighments", headers=H["operator"], json={"vehicle_number": "TN72CD5678", "manual": man})
    assert r.status_code == 201 and r.json()["weight_source"] == "manual"
    sim.set(21000)
    done = client.post(f"/api/weighments/{r.json()['id']}/second-weight", headers=H["operator"], json={}).json()
    assert "manual_weight" in done["flags"]
    alerts = client.get("/api/reports/alerts", headers=H["manager"]).json()
    assert any(a["type"] == "manual_weight" for a in alerts)


def test_unstable_scale_blocks_capture(client, H, sim, ids):
    from app.config import settings
    settings.scale_timeout_s = 0.3
    sim.set(15000, stable=False)
    r = client.post("/api/weighments", headers=H["operator"], json={"vehicle_number": "TN76XY9012"})
    assert r.status_code == 503
    settings.scale_timeout_s = 6.0


def test_ticket_print_reprint_and_qr(client, H, sim, ids):
    w = weigh(client, H, sim, ids, "TN76XY9012", 7000, 19000)
    p1 = client.post(f"/api/weighments/{w['id']}/print", headers=H["operator"], json={})
    assert p1.status_code == 200 and "data:image/png;base64" in p1.json()["content"]
    p2 = client.post(f"/api/weighments/{w['id']}/print", headers=H["operator"], json={})
    assert p2.status_code == 422                       # reprint needs a reason
    p3 = client.post(f"/api/weighments/{w['id']}/print", headers=H["operator"], json={"reprint_reason": "paper jam", "format": "text"})
    assert p3.status_code == 200 and "DUPLICATE COPY #2" in p3.json()["content"]


def test_daily_dispatch_report(client, H, sim, ids):
    rep = client.get("/api/reports/daily-dispatch", headers=H["manager"]).json()
    assert rep["totals"]["trips"] >= 3 and rep["by_material"]
    assert client.get("/api/reports/daily-dispatch?format=xlsx", headers=H["manager"]).status_code == 200
    assert client.get("/api/reports/daily-dispatch?format=pdf", headers=H["manager"]).content[:4] == b"%PDF"
