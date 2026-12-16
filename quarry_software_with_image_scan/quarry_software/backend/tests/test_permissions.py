from conftest import _login, weigh


def test_operator_cannot_cancel_approve_or_edit(client, H, sim, ids):
    w = weigh(client, H, sim, ids, "TN72AB1234", 9000, 24000)
    op = H["operator"]
    assert client.post(f"/api/weighments/{w['id']}/cancel", headers=op, json={"reason": "operator tries"}).status_code == 403
    assert client.get("/api/corrections", headers=op).status_code == 403
    assert client.patch(f"/api/weighments/{w['id']}", headers=op, json={"net_weight": 1}).status_code == 405
    assert client.delete(f"/api/weighments/{w['id']}", headers=op).status_code == 405   # no hard deletes
    assert client.patch(f"/api/customers/{ids['cust']}", headers=op, json={"credit_limit": 1}).status_code == 403


def test_correction_and_cancel_approval_flow(client, H, sim, ids):
    w = weigh(client, H, sim, ids, "TN72AB1234", 9000, 24000)
    op, mgr = H["operator"], H["manager"]
    bad = client.post(f"/api/weighments/{w['id']}/corrections", headers=op,
                      json={"reason": "fix weight please", "proposed_changes": {"net_weight": 99999}})
    assert bad.status_code == 422                       # weights are never editable
    ok = client.post(f"/api/weighments/{w['id']}/corrections", headers=op,
                     json={"reason": "wrong material entered", "proposed_changes": {"material_id": ids["mat"]["12MM"]}})
    assert ok.status_code == 201
    assert client.post(f"/api/corrections/{ok.json()['id']}/approve", headers=op, json={}).status_code == 403
    assert client.post(f"/api/corrections/{ok.json()['id']}/approve", headers=mgr, json={"note": "ok"}).status_code == 200
    assert client.get(f"/api/weighments/{w['id']}", headers=op).json()["material_id"] == ids["mat"]["12MM"]
    c = client.post(f"/api/weighments/{w['id']}/corrections", headers=op,
                    json={"request_type": "cancel", "reason": "customer refused load"}).json()
    assert client.post(f"/api/corrections/{c['id']}/approve", headers=mgr, json={}).status_code == 200
    d = client.get(f"/api/weighments/{w['id']}", headers=op).json()
    assert d["status"] == "cancelled" and d["cancel_reason"] == "customer refused load"
    logs = client.get(f"/api/reports/audit-log?record_id={w['id']}", headers=H["owner"]).json()
    assert {"cancel", "correction_applied"} <= {l["action"] for l in logs}


def test_accountant_cannot_weigh(client, H):
    r = client.post("/api/weighments", headers=H["accountant"], json={"vehicle_number": "TN72AB1234"})
    assert r.status_code == 403
    assert client.get("/api/reports/daily-dispatch", headers=H["accountant"]).status_code == 200


def test_unauthenticated_and_bad_login(client):
    assert client.get("/api/weighments").status_code == 401
    r = client.post("/api/auth/login", json={"tenant_code": "DEMO", "username": "owner", "password": "nope"})
    assert r.status_code == 401


def test_tenant_isolation(client, H, sim, ids):
    w = weigh(client, H, sim, ids, "TN72AB1234", 9000, 24000)
    other = _login(client, "owner", tenant="OTHER") if False else None
    r = client.post("/api/auth/login", json={"tenant_code": "OTHER", "username": "owner", "password": "Owner@123"})
    oh = {"Authorization": f"Bearer {r.json()['access_token']}"}
    assert client.get(f"/api/weighments/{w['id']}", headers=oh).status_code == 404
    assert client.get("/api/weighments", headers=oh).json() == []
    assert all(c["tenant_id"] != "" for c in client.get("/api/customers", headers=oh).json())
    assert not any(v["id"] in ids["veh"].values() for v in client.get("/api/vehicles", headers=oh).json())
