import os
import tempfile

from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app import sync_service
from app.db import SessionLocal
from app.models import Base, Customer, SyncQueue, Weighment
from app.seed import seed_tenant
from conftest import weigh


def _cloud():
    eng = create_engine(f"sqlite:///{tempfile.mkdtemp()}/cloud.db")
    Base.metadata.create_all(eng)
    S = sessionmaker(bind=eng, expire_on_commit=False)
    db = S()
    tid, sid = seed_tenant(db, demo_data=False)       # same deterministic ids as local
    return db, tid


def test_queue_push_and_conflict_rules(client, H, sim, ids):
    w = weigh(client, H, sim, ids, "TN76XY9012", 7000, 17000)
    cloud, tid = _cloud()
    with SessionLocal() as local:
        local_tid = local.get(Weighment, w["id"]).tenant_id
        assert local_tid == tid
        q = local.execute(select(SyncQueue).where(SyncQueue.status == "pending").order_by(SyncQueue.created_at)).scalars().all()
        assert q, "mutations must land in the sync queue"
        # the cloud must receive masters (vehicles etc.) before tickets; seed them first like a pull would
        masters = [SyncQueue(table_name="customers", payload=c) for c in []]
        from app.audit import snapshot
        from app.models import Vehicle, Material, Driver, Destination
        for M, t in ((Customer, "customers"), (Vehicle, "vehicles"), (Material, "materials"), (Driver, "drivers"), (sync_service.m.Destination, "destinations")):
            for row in local.execute(select(M)).scalars():
                if row.tenant_id == tid:
                    sync_service.apply_change(cloud, tid, {"table": t, "payload": snapshot(row)})
        cloud.commit()
        results = [sync_service.apply_change(cloud, tid, {"table": i.table_name, "payload": i.payload}) for i in q
                   if i.table_name in ("weighments", "weighment_photos", "audit_logs")]
        cloud.commit()
        assert set(results) <= {"inserted", "updated", "exists"}
        got = cloud.get(Weighment, w["id"])
        assert got.status == "completed" and got.net_weight == 10000

        # append-only: a stale 'open' copy can never roll a completed ticket back
        stale = dict(q[0].payload) if q[0].table_name == "weighments" else None
        first = next(i for i in q if i.table_name == "weighments")
        assert sync_service.apply_change(cloud, tid, {"table": "weighments", "payload": first.payload}) in ("exists", "updated")
        assert cloud.get(Weighment, w["id"]).status == "completed"

        # masters: server wins
        cust = local.execute(select(Customer)).scalars().first()
        payload = snapshot(cust); payload["name"] = "LOCAL EDIT"
        assert sync_service.apply_change(cloud, tid, {"table": "customers", "payload": payload}) == "server_wins"
        assert cloud.get(Customer, cust.id).name != "LOCAL EDIT"

        # cross-tenant data is rejected
        bad = dict(payload); bad["tenant_id"] = "someone-else"
        assert sync_service.apply_change(cloud, tid, {"table": "customers", "payload": bad}) == "rejected"


def test_pull_overwrites_local_masters():
    cloud, tid = _cloud()
    from app.audit import snapshot
    with SessionLocal() as local:
        c = local.execute(select(Customer)).scalars().first()
        p = snapshot(c); p["name"] = "Renamed On Server"
        sync_service.apply_pull(local, [{"table": "customers", "payload": p}])
        local.commit()
        assert local.get(Customer, c.id).name == "Renamed On Server"
        assert local.get(Customer, c.id).sync_status == "synced"
