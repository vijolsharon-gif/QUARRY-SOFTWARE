"""Audit trail + sync-queue helpers. Every create/update/cancel goes through here."""
from datetime import date, datetime
from decimal import Decimal

from .config import settings
from .models import AuditLog, SyncMixin, SyncQueue, SYNCED_TABLES, uid, utcnow


def jsonable(v):
    if isinstance(v, (datetime, date)):
        return v.isoformat()
    if isinstance(v, Decimal):
        return float(v)
    return v


def snapshot(obj) -> dict:
    return {c.key: jsonable(getattr(obj, c.key)) for c in obj.__table__.columns}


def record(ctx, action: str, obj=None, *, old=None, new=None, table=None, record_id=None):
    db = ctx.db
    db.flush()
    table = table or obj.__tablename__
    if new is None and obj is not None:
        new = snapshot(obj)
    entry = AuditLog(
        id=uid(), tenant_id=ctx.tenant_id, site_id=ctx.site_id,
        user_id=ctx.user.id if ctx.user else None, action=action, table_name=table,
        record_id=record_id or (obj.id if obj is not None else None),
        old_value=old, new_value=new, timestamp=utcnow(),
        device_id=settings.device_id, ip=ctx.ip,
    )
    db.add(entry)
    db.flush()
    if obj is not None and table in SYNCED_TABLES:
        _queue(ctx, table, obj.id, new)
    _queue(ctx, "audit_logs", entry.id, snapshot(entry))
    return entry


def _queue(ctx, table, record_id, payload):
    ctx.db.add(SyncQueue(
        id=uid(), tenant_id=ctx.tenant_id, site_id=ctx.site_id, table_name=table,
        record_id=record_id, payload=payload, device_id=settings.device_id))


def create(ctx, Model, action="create", **kw):
    kw.setdefault("tenant_id", ctx.tenant_id)
    if issubclass(Model, SyncMixin) and "site_id" in Model.__table__.c:
        kw.setdefault("site_id", ctx.site_id)
    obj = Model(id=uid(), created_by=ctx.user.id if ctx.user else None, **kw)
    ctx.db.add(obj)
    ctx.db.flush()
    record(ctx, action, obj)
    return obj


def update(ctx, obj, changes: dict, action="update"):
    old = snapshot(obj)
    for k, v in changes.items():
        setattr(obj, k, v)
    obj.sync_status = "pending"
    ctx.db.flush()
    record(ctx, action, obj, old=old)
    return obj
