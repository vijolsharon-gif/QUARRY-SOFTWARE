"""Local<->cloud sync. Rules: masters = server wins; tickets/logs = append-only
(a ticket may only move forward open -> completed -> cancelled)."""
import os
from datetime import date, datetime
from decimal import Decimal

import httpx
from sqlalchemy import Date, DateTime, Numeric, select

from . import models as m
from .audit import snapshot
from .config import settings
from .models import SyncQueue, utcnow

MASTERS = ["users", "user_roles", "customers", "vehicles", "drivers", "materials", "rate_cards",
           "rate_card_items", "destinations", "stockyards", "equipment", "fuel_tanks", "settings"]
MODELS = {c.__tablename__: c for c in [
    m.User, m.UserRole, m.Setting, m.Customer, m.Vehicle, m.Driver, m.Material, m.RateCard, m.RateCardItem,
    m.Destination, m.Stockyard, m.Weighment, m.WeighmentPhoto, m.TicketCorrectionRequest, m.TicketPrintLog, m.AuditLog,
    m.Quotation, m.QuotationItem, m.DeliveryChallan, m.Invoice, m.InvoiceItem, m.Payment, m.PaymentAllocation,
    m.NotificationLog, m.Equipment, m.StockLedger, m.ProductionEntry, m.ProductionOutput,
    m.DowntimeLog, m.ElectricityReading, m.StockAdjustment, m.FuelTank, m.FuelPurchase, m.FuelIssue,
    m.ServiceSchedule, m.MaintenanceTicket, m.SparePart, m.SpareIssue, m.Employee, m.AttendanceLog,
    m.EmployeeAdvance, m.Payslip, m.ExpenseCategory, m.Expense, m.BlastLog, m.ExplosiveStock,
    m.ExcavationLog, m.Permit, m.RoyaltyRate, m.LeaseLicence]}
RANK = {"open": 0, "completed": 1, "cancelled": 2}
BILLING_UPD_TABLES = {"quotations", "delivery_challans", "invoices", "payments", "payment_allocations",
                      "production_entries", "stock_adjustments", "fuel_purchases", "fuel_issues"}


def coerce(Model, payload: dict) -> dict:
    out = {}
    for c in Model.__table__.columns:
        if c.key not in payload:
            continue
        v = payload[c.key]
        if v is not None:
            if isinstance(c.type, DateTime):
                v = datetime.fromisoformat(v)
            elif isinstance(c.type, Date):
                v = date.fromisoformat(v)
            elif isinstance(c.type, Numeric):
                v = Decimal(str(v))
        out[c.key] = v
    return out


def apply_change(db, tenant_id: str, ch: dict) -> str:
    """Apply one pushed change on the receiving side. Returns a status string."""
    Model = MODELS.get(ch.get("table"))
    p = ch.get("payload") or {}
    if Model is None or p.get("tenant_id") != tenant_id or not p.get("id"):
        return "rejected"
    data = coerce(Model, p)
    if "sync_status" in data:
        data["sync_status"] = "synced"
    existing = db.get(Model, p["id"])
    if existing is None:
        db.add(Model(**data))
        db.flush()
        return "inserted"
    t = Model.__tablename__
    if t in MASTERS:
        return "server_wins"
    if t == "weighments" and RANK[p["status"]] > RANK[existing.status]:
        for k, v in data.items():
            if k not in ("id", "ticket_no", "ticket_seq", "tenant_id", "site_id", "created_at"):
                setattr(existing, k, v)
        db.flush()
        return "updated"
    if t in BILLING_UPD_TABLES:
        new_ts = data.get("updated_at")
        if p.get("status") == "cancelled" or (new_ts and existing.updated_at and new_ts > existing.updated_at):
            if existing.status != "cancelled":
                for k, v in data.items():
                    if k not in ("id", "tenant_id", "site_id", "created_at"):
                        setattr(existing, k, v)
                db.flush()
                return "updated"
    return "exists"


def pull_changes(db, tenant_id: str, since: datetime) -> dict:
    out, cursor = [], since
    for t in MASTERS:
        Model = MODELS[t]
        for r in db.execute(select(Model).where(Model.tenant_id == tenant_id, Model.updated_at > since)
                            .order_by(Model.updated_at)).scalars():
            out.append({"table": t, "payload": snapshot(r)})
            cursor = max(cursor, r.updated_at)
    return {"changes": out, "cursor": cursor.isoformat()}


def apply_pull(db, changes: list[dict]):
    """Local side: server overwrites masters."""
    for ch in changes:
        Model = MODELS[ch["table"]]
        data = coerce(Model, ch["payload"])
        data["sync_status"] = "synced"
        obj = db.get(Model, data["id"])
        if obj is None:
            db.add(Model(**data))
        else:
            for k, v in data.items():
                setattr(obj, k, v)
        db.flush()


def _get_cursor(db, tenant_id):
    s = db.execute(select(m.Setting).where(m.Setting.tenant_id == tenant_id, m.Setting.key == "sync.cursor",
                                           m.Setting.site_id.is_(None))).scalar_one_or_none()
    return s


def run_sync(db, tenant_id: str, client: httpx.Client | None = None, batch: int = 200) -> dict:
    if not settings.cloud_url:
        return {"ok": False, "error": "QMS_CLOUD_URL is not configured"}
    hdr = {"Authorization": f"Bearer {settings.cloud_token}"}
    c = client or httpx.Client(base_url=settings.cloud_url, timeout=30, headers=hdr)
    sent = failed = 0
    try:
        while True:
            items = db.execute(select(SyncQueue).where(SyncQueue.tenant_id == tenant_id, SyncQueue.status != "sent")
                               .order_by(SyncQueue.created_at).limit(batch)).scalars().all()
            if not items:
                break
            res = c.post("/sync/push", json={"device_id": settings.device_id, "changes": [
                {"table": i.table_name, "payload": i.payload} for i in items]})
            res.raise_for_status()
            for it, r in zip(items, res.json()["results"]):
                it.attempts += 1
                if r == "failed":
                    it.status, failed = "failed", failed + 1
                    it.last_error = "rejected by server"
                else:
                    it.status, sent = "sent", sent + 1
                    Model = MODELS.get(it.table_name)
                    row = Model and db.get(Model, it.record_id)
                    if row is not None and hasattr(row, "sync_status"):
                        row.sync_status = "synced"
                    if it.table_name == "weighment_photos" and row is not None:
                        _upload_photo(c, row)
            db.commit()
            if failed and failed >= len(items):
                break
        cur = _get_cursor(db, tenant_id)
        since = datetime.fromisoformat(cur.value["v"]) if cur else datetime(1970, 1, 1)
        res = c.get("/sync/pull", params={"since": since.isoformat()})
        res.raise_for_status()
        body = res.json()
        apply_pull(db, body["changes"])
        site = db.execute(select(m.Site).where(m.Site.tenant_id == tenant_id)).scalars().first()
        if cur:
            cur.value = {"v": body["cursor"]}
        else:
            db.add(m.Setting(id=m.uid(), tenant_id=tenant_id, site_id=None, key="sync.cursor",
                             value={"v": body["cursor"]}, sync_status="synced"))
        db.commit()
        return {"ok": True, "pushed": sent, "failed": failed, "pulled": len(body["changes"])}
    except httpx.HTTPError as e:
        db.rollback()
        return {"ok": False, "error": f"Cloud unreachable or rejected: {e}"}


def _upload_photo(c, photo):
    path = os.path.join(settings.data_dir, photo.file_path)
    if os.path.exists(path):
        with open(path, "rb") as f:
            c.post("/sync/photo", params={"path": photo.file_path}, files={"file": f}).raise_for_status()
