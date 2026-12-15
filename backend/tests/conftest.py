import os
import tempfile

_tmp = tempfile.mkdtemp()
os.environ["QMS_DATABASE_URL"] = f"sqlite:///{_tmp}/test.db"
os.environ["QMS_DATA_DIR"] = _tmp
os.environ["QMS_SECRET_KEY"] = "test-secret"
os.environ["QMS_SCALE_MODE"] = "simulator"
os.environ["QMS_CAMERA_MODE"] = "simulator"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.db import SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Base  # noqa: E402
from app.seed import seed_tenant  # noqa: E402
from app.services import scale  # noqa: E402

Base.metadata.create_all(engine)
with SessionLocal() as s:
    seed_tenant(s)
    seed_tenant(s, code="OTHER", name="Other Co", site_code="OTH1")


@pytest.fixture(scope="session")
def client():
    return TestClient(app)


def _login(client, role, tenant="DEMO"):
    pw = {"owner": "Owner@123", "manager": "Manager@123", "operator": "Operator@123",
          "accountant": "Account@123", "store": "Store@1234", "supervisor": "Super@1234"}[role]
    r = client.post("/api/auth/login", json={"tenant_code": tenant, "username": role, "password": pw})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture(scope="session")
def H(client):
    return {r: _login(client, r) for r in ("owner", "manager", "operator", "accountant", "store", "supervisor")}


@pytest.fixture
def sim():
    s = scale.get_scale()
    yield s
    s.set(0, True)


@pytest.fixture(scope="session")
def ids(client, H):
    g = lambda p: client.get(f"/api/{p}", headers=H["manager"]).json()
    return {"veh": {v["number"]: v["id"] for v in g("vehicles")},
            "mat": {m["code"]: m["id"] for m in g("materials")},
            "cust": g("customers")[1]["id"], "drv": g("drivers")[0]["id"], "dst": g("destinations")[0]["id"]}


def weigh(client, H, sim, ids, veh, empty, loaded, **extra):
    """Full two-pass ticket helper: empty first, then loaded."""
    sim.set(empty)
    r = client.post("/api/weighments", headers=H["operator"], json={
        "vehicle_number": veh, "customer_id": ids["cust"], "material_id": ids["mat"]["20MM"],
        "driver_id": ids["drv"], "destination_id": ids["dst"], **extra})
    assert r.status_code == 201, r.text
    sim.set(loaded)
    r2 = client.post(f"/api/weighments/{r.json()['id']}/second-weight", headers=H["operator"], json={})
    assert r2.status_code == 200, r2.text
    return r2.json()
