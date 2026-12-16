import os
import time
from datetime import date, datetime, timedelta, timezone
from typing import Optional
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse
from sqlalchemy import func, or_, select

from .. import audit
from ..config import settings
from ..deps import Ctx, require, user_perms
from ..models import (Customer, Destination, Driver, Material, Permit, RoyaltyRate, Setting, Site, Stockyard,
                      Tenant, TicketCorrectionRequest, TicketPrintLog, User, Vehicle, Weighment,
                      WeighmentPhoto, utcnow)
from ..numbering import next_number
from ..schemas import (CancelIn, CorrectionIn, DecisionIn, ManualWeight, PrintIn, SecondWeight,
                       WeighmentCreate, norm_vehicle)
from ..security import verify_secret
from ..services import camera, credit, excel_store, scale, stock_service, ticket

router = APIRouter(tags=["weighbridge"])
EDITABLE_FIELDS = {"customer_id", "material_id", "driver_id", "destination_id", "stockyard_id",
                   "vehicle_id", "remarks", "permit_id"}   # weights are never editable
_pin_fails: dict[str, list[float]] = {}


# ------------------------------------------------------------------ helpers
def get_setting(ctx: Ctx, key: str, default=None):
    rows = ctx.db.execute(select(Setting).where(
        Setting.tenant_id == ctx.tenant_id, Setting.key == key,
        or_(Setting.site_id == ctx.site_id, Setting.site_id.is_(None)))).scalars().all()
    rows.sort(key=lambda r: r.site_id is None)          # site-level first
    return rows[0].value.get("v", default) if rows and rows[0].value else default


def site_of(ctx: Ctx) -> Site:
    return ctx.db.get(Site, ctx.site_id)


def local_today(ctx: Ctx) -> date:
    return datetime.now(ZoneInfo(site_of(ctx).timezone)).date()


def day_bounds(ctx: Ctx, d: date) -> tuple[datetime, datetime]:
    tz = ZoneInfo(site_of(ctx).timezone)
    start = datetime(d.year, d.month, d.day, tzinfo=tz)
    f = lambda x: x.astimezone(timezone.utc).replace(tzinfo=None)
    return f(start), f(start + timedelta(days=1))


def master(ctx: Ctx, Model, id_: Optional[str], label: str):
    if not id_:
        return None
    o = ctx.db.get(Model, id_)
    if not o or o.tenant_id != ctx.tenant_id:
        raise HTTPException(422, f"Unknown {label}")
    if getattr(o, "status", "active") != "active":
        raise HTTPException(422, f"{label} is inactive")
    return o


def flag(w: Weighment, f: str):
    if f not in (w.flags or []):
        w.flags = [*(w.flags or []), f]


def get_weighment(ctx: Ctx, wid: str) -> Weighment:
    w = ctx.db.get(Weighment, wid)
    if not w or w.tenant_id != ctx.tenant_id or w.site_id != ctx.site_id:
        raise HTTPException(404, "Ticket not found")
    return w


def verify_pin(ctx: Ctx, username: str, pin: str) -> User:
    key = f"{ctx.tenant_id}:{username}"
    recent = [t for t in _pin_fails.get(key, []) if time.time() - t < 600]
    if len(recent) >= 5:
        raise HTTPException(429, "PIN locked for 10 minutes after repeated failures")
    u = ctx.db.execute(select(User).where(User.tenant_id == ctx.tenant_id, User.username == username,
                                          User.is_active.is_(True))).scalar_one_or_none()
    if not u or "weighment.manual" not in user_perms(ctx.db, u.id) or not verify_secret(pin, u.pin_hash):
        _pin_fails[key] = recent + [time.time()]
        audit.record(ctx, "manual_pin_failed", table="weighments", new={"approver": username})
        ctx.db.commit()
        raise HTTPException(403, "Manager PIN rejected")
    _pin_fails.pop(key, None)
    return u


def resolve_weight(ctx: Ctx, manual: Optional[ManualWeight]):
    """Returns (kg, source, manual_reason, approver_id). Manual entry needs manager PIN."""
    if manual is None:
        try:
            return scale.capture_stable().weight, "auto", None, None
        except scale.ScaleError as e:
            raise HTTPException(503, str(e))
    approver = verify_pin(ctx, manual.approver_username, manual.manager_pin)
    return manual.weight, "manual", manual.reason.strip(), approver.id


def capture_photos(ctx: Ctx, w: Weighment, stage: str):
    code, got = site_of(ctx).code, 0
    for cam in ("front", "rear"):
        rel = camera.capture(code, w.ticket_no, stage, cam)
        if rel:
            audit.create(ctx, WeighmentPhoto, weighment_id=w.id, stage=stage, camera=cam, file_path=rel)
            got += 1
    if not got:
        flag(w, "photo_missing")


def finalise(ctx: Ctx, w: Weighment, v: Vehicle):
    net = w.gross_weight - w.tare_weight
    w.net_weight, w.status, w.completed_at = net, "completed", utcnow()
    if w.material_id and net > 0:
        rr = ctx.db.execute(select(RoyaltyRate).where(
            RoyaltyRate.tenant_id == ctx.tenant_id, RoyaltyRate.material_id == w.material_id,
            RoyaltyRate.status == "active",
        ).order_by(RoyaltyRate.effective_from.desc())).scalars().first()
        if rr:
            w.royalty_amount = round((net / 1000.0) * float(rr.rate_per_tonne), 2)
    if w.permit_id and net > 0:
        perm = ctx.db.get(Permit, w.permit_id)
        if perm and perm.tenant_id == ctx.tenant_id:
            perm.quantity_used_tonnes = round(float(perm.quantity_used_tonnes) + (net / 1000.0), 3)
            if float(perm.quantity_used_tonnes) >= float(perm.quantity_allowed_tonnes):
                perm.status = "exhausted"
    if net == 0:
        flag(w, "zero_value")
    if v.capacity_kg and net > v.capacity_kg * 1.1:
        flag(w, "overload")
    if w.weight_source == "manual":
        flag(w, "manual_weight")
    if w.tare_source == "weighed":
        days = get_setting(ctx, "tare.expiry_days", settings_default_expiry())
        expired = v.tare_updated_at is None or utcnow() - v.tare_updated_at > timedelta(days=days)
        if v.default_tare_weight is None or expired or abs(v.default_tare_weight - w.tare_weight) >= 100:
            audit.update(ctx, v, {"default_tare_weight": w.tare_weight, "tare_updated_at": utcnow()},
                         action="tare_update")


def settings_default_expiry() -> int:
    return 30


def names(db, Model, ids, attr="name"):
    ids = {i for i in ids if i}
    if not ids:
        return {}
    return {r.id: getattr(r, attr) for r in db.execute(select(Model).where(Model.id.in_(ids))).scalars()}


def serialize(ctx: Ctx, rows: list[Weighment]) -> list[dict]:
    db = ctx.db
    dn = names(db, Driver, [w.driver_id for w in rows]); cn = names(db, Customer, [w.customer_id for w in rows])
    mn = names(db, Material, [w.material_id for w in rows]); sn = names(db, Destination, [w.destination_id for w in rows])
    on = names(db, User, [w.operator_id for w in rows], "full_name")
    out = []
    for w in rows:
        d = audit.snapshot(w)
        d.update(driver=dn.get(w.driver_id, ""), customer=cn.get(w.customer_id, ""),
                 material=mn.get(w.material_id, ""), destination=sn.get(w.destination_id, ""),
                 operator=on.get(w.operator_id, ""))
        d["gross_time"], d["tare_time"], d["completed_at"] = w.gross_time, w.tare_time, w.completed_at  # raw dt for printing
        out.append(d)
    return out


# ------------------------------------------------------------------ create / complete
@router.post("/weighments", status_code=201)
def create_weighment(body: WeighmentCreate, ctx: Ctx = Depends(require("weighment.create"))):
    db = ctx.db
    if body.vehicle_id:
        v = master(ctx, Vehicle, body.vehicle_id, "Vehicle")
    elif body.vehicle_number:
        v = db.execute(select(Vehicle).where(Vehicle.tenant_id == ctx.tenant_id,
                                             Vehicle.number == norm_vehicle(body.vehicle_number))).scalar_one_or_none()
        if not v or v.status != "active":
            raise HTTPException(422, "Vehicle not registered or inactive - add it first")
    else:
        raise HTTPException(422, "vehicle_id or vehicle_number is required")
    dup = db.execute(select(Weighment.ticket_no).where(Weighment.tenant_id == ctx.tenant_id,
                                                        Weighment.vehicle_id == v.id,
                                                        Weighment.status == "open")).scalar_one_or_none()
    if dup:
        raise HTTPException(409, f"Vehicle already has an open ticket ({dup})")
    cust = master(ctx, Customer, body.customer_id, "Customer")
    master(ctx, Driver, body.driver_id, "Driver")
    master(ctx, Material, body.material_id, "Material"); master(ctx, Destination, body.destination_id, "Destination")
    master(ctx, Stockyard, body.stockyard_id, "Stockyard")

    stored = None
    if body.use_stored_tare:
        days = get_setting(ctx, "tare.expiry_days", settings_default_expiry())
        if body.first_stage != "gross":
            raise HTTPException(422, "Stored tare requires the gross weight to be captured first")
        if v.default_tare_weight is None or v.tare_updated_at is None:
            raise HTTPException(422, "No stored tare for this vehicle")
        if utcnow() - v.tare_updated_at > timedelta(days=days):
            raise HTTPException(422, f"Stored tare expired (older than {days} days) - weigh the empty vehicle")
        stored = v.default_tare_weight

    kg, source, reason, approver = resolve_weight(ctx, body.manual)
    local = datetime.now(ZoneInfo(site_of(ctx).timezone)).date()
    est_net = (kg - stored) if stored is not None else None
    unit_rate, est_amt = credit.estimate_weighment_amount(db, ctx.tenant_id, body.material_id, body.customer_id, est_net, local)
    ov_by, ov_reason = credit.enforce_credit_limit(ctx, cust, est_amt, body.credit_override)
    prefix = get_setting(ctx, "ticket.prefix", f"T-{site_of(ctx).code}-")
    ticket_no, seq = next_number(db, ctx.tenant_id, ctx.site_id, "ticket", prefix, local)
    now = utcnow()
    w = audit.create(ctx, Weighment, ticket_no=ticket_no, ticket_seq=seq, vehicle_id=v.id, vehicle_no=v.number,
                     driver_id=body.driver_id, customer_id=body.customer_id, material_id=body.material_id,
                     destination_id=body.destination_id, stockyard_id=body.stockyard_id, permit_id=body.permit_id,
                     unit_rate=unit_rate, estimated_amount=est_amt if est_net else None,
                     credit_override_by=ov_by, credit_override_reason=ov_reason,
                     remarks=body.remarks, first_stage=body.first_stage, weight_source=source,
                     manual_reason=reason, manual_approved_by=approver, operator_id=ctx.user.id,
                     status="open", flags=[])
    if ov_by:
        flag(w, "credit_override")
        audit.record(ctx, "credit_override", table="weighments", record_id=w.id,
                     new={"customer_id": body.customer_id, "approver": ov_by, "reason": ov_reason})
    setattr(w, f"{body.first_stage}_weight", kg)
    setattr(w, f"{body.first_stage}_time", now)
    capture_photos(ctx, w, body.first_stage)
    if stored is not None:
        if kg < stored:
            raise HTTPException(422, "Gross weight is below the stored tare - weigh the empty vehicle instead")
        w.tare_weight, w.tare_time, w.tare_source = stored, now, "stored"
        flag(w, "stored_tare")
        finalise(ctx, w, v)
        stock_service.record_weighment_dispatch(ctx, w, local)
    audit.record(ctx, "weigh_first" if stored is None else "weigh_complete", w)
    db.commit()
    excel_store.sync_site_workbook_safe(db, ctx.tenant_id, ctx.site_id)
    return serialize(ctx, [w])[0]


@router.post("/weighments/{wid}/second-weight")
def second_weight(wid: str, body: SecondWeight, ctx: Ctx = Depends(require("weighment.create"))):
    w = get_weighment(ctx, wid)
    if w.status != "open":
        raise HTTPException(409, f"Ticket is {w.status}")
    kg, source, reason, approver = resolve_weight(ctx, body.manual)
    stage = "tare" if w.first_stage == "gross" else "gross"
    gross = kg if stage == "gross" else w.gross_weight
    tare = kg if stage == "tare" else w.tare_weight
    if gross < tare:
        raise HTTPException(422, f"Gross ({gross} kg) cannot be less than tare ({tare} kg) - check the sequence")
    net_kg = gross - tare
    local = datetime.now(ZoneInfo(site_of(ctx).timezone)).date()
    unit_rate, est_amt = credit.estimate_weighment_amount(ctx.db, ctx.tenant_id, w.material_id, w.customer_id, net_kg, local)
    if w.customer_id and not w.credit_override_by:
        cust = ctx.db.get(Customer, w.customer_id)
        ov_by, ov_reason = credit.enforce_credit_limit(ctx, cust, est_amt, body.credit_override)
        if ov_by:
            w.credit_override_by, w.credit_override_reason = ov_by, ov_reason
            flag(w, "credit_override")
            audit.record(ctx, "credit_override", table="weighments", record_id=w.id,
                         new={"customer_id": w.customer_id, "approver": ov_by, "reason": ov_reason})
    old = audit.snapshot(w)
    w.unit_rate, w.estimated_amount = unit_rate, est_amt
    setattr(w, f"{stage}_weight", kg)
    setattr(w, f"{stage}_time", utcnow())
    if source == "manual":
        w.weight_source, w.manual_reason, w.manual_approved_by = "manual", reason, approver
    capture_photos(ctx, w, stage)
    finalise(ctx, w, db_vehicle(ctx, w))
    stock_service.record_weighment_dispatch(ctx, w, local)
    w.sync_status = "pending"
    audit.record(ctx, "weigh_complete", w, old=old)
    ctx.db.commit()
    excel_store.sync_site_workbook_safe(ctx.db, ctx.tenant_id, ctx.site_id)
    return serialize(ctx, [w])[0]


def db_vehicle(ctx, w):
    return ctx.db.get(Vehicle, w.vehicle_id)


# ------------------------------------------------------------------ read
@router.get("/weighments")
def list_weighments(date_from: Optional[date] = None, date_to: Optional[date] = None,
                    status: Optional[str] = None, vehicle: Optional[str] = None,
                    customer_id: Optional[str] = None, q: Optional[str] = None,
                    limit: int = Query(100, le=500), offset: int = 0,
                    ctx: Ctx = Depends(require("weighment.read"))):
    stmt = select(Weighment).where(Weighment.tenant_id == ctx.tenant_id, Weighment.site_id == ctx.site_id)
    if date_from:
        stmt = stmt.where(Weighment.created_at >= day_bounds(ctx, date_from)[0])
    if date_to:
        stmt = stmt.where(Weighment.created_at < day_bounds(ctx, date_to)[1])
    if status:
        stmt = stmt.where(Weighment.status == status)
    if vehicle:
        stmt = stmt.where(Weighment.vehicle_no.ilike(f"%{norm_vehicle(vehicle)}%"))
    if customer_id:
        stmt = stmt.where(Weighment.customer_id == customer_id)
    if q:
        stmt = stmt.where(Weighment.ticket_no.ilike(f"%{q}%"))
    rows = ctx.db.execute(stmt.order_by(Weighment.created_at.desc()).limit(limit).offset(offset)).scalars().all()
    return [{k: v.isoformat() if isinstance(v, datetime) else v for k, v in d.items()} for d in serialize(ctx, rows)]


@router.get("/weighments/{wid}")
def weighment_detail(wid: str, ctx: Ctx = Depends(require("weighment.read"))):
    w = get_weighment(ctx, wid)
    d = serialize(ctx, [w])[0]
    d = {k: v.isoformat() if isinstance(v, datetime) else v for k, v in d.items()}
    photos = ctx.db.execute(select(WeighmentPhoto).where(WeighmentPhoto.weighment_id == w.id)).scalars()
    corr = ctx.db.execute(select(TicketCorrectionRequest).where(TicketCorrectionRequest.ticket_id == w.id)).scalars()
    prints = ctx.db.scalar(select(func.count()).select_from(TicketPrintLog).where(TicketPrintLog.ticket_id == w.id))
    return d | {"photos": [audit.snapshot(p) for p in photos],
                "corrections": [audit.snapshot(c) for c in corr], "print_count": prints}


@router.get("/weighments/{wid}/photos/{pid}/file")
def photo_file(wid: str, pid: str, ctx: Ctx = Depends(require("weighment.read"))):
    w = get_weighment(ctx, wid)
    p = ctx.db.get(WeighmentPhoto, pid)
    if not p or p.weighment_id != w.id:
        raise HTTPException(404, "Photo not found")
    full = os.path.realpath(os.path.join(settings.data_dir, p.file_path))
    if not full.startswith(os.path.realpath(settings.data_dir)) or not os.path.exists(full):
        raise HTTPException(404, "File missing")
    return FileResponse(full, media_type="image/jpeg")


# ------------------------------------------------------------------ printing
def ticket_dict(ctx: Ctx, w: Weighment) -> dict:
    return serialize(ctx, [w])[0]


@router.get("/weighments/{wid}/ticket")
def ticket_preview(wid: str, ctx: Ctx = Depends(require("weighment.read"))):
    w = get_weighment(ctx, wid)
    return _render(ctx, w, 1, None)


def _render(ctx, w, copy_no, fmt):
    if w.status != "completed":
        raise HTTPException(409, "Only completed tickets can be printed")
    tenant = ctx.db.get(Tenant, ctx.tenant_id)
    header = get_setting(ctx, "ticket.header", [tenant.name, site_of(ctx).name, "WEIGHMENT TICKET"])
    fmt = fmt or ("text" if get_setting(ctx, "ticket.template", "thermal80") == "dotmatrix" else "html")
    d = ticket_dict(ctx, w)
    content = ticket.render_html(d, header, copy_no) if fmt == "html" else ticket.render_text(d, header, copy_no)
    return {"format": fmt, "copy_no": copy_no, "content": content}


@router.post("/weighments/{wid}/print")
def print_ticket(wid: str, body: PrintIn, ctx: Ctx = Depends(require("weighment.print"))):
    w = get_weighment(ctx, wid)
    prior = ctx.db.scalar(select(func.count()).select_from(TicketPrintLog).where(TicketPrintLog.ticket_id == w.id))
    if prior and not (body.reprint_reason or "").strip():
        raise HTTPException(422, "A reason is required to reprint a ticket")
    out = _render(ctx, w, prior + 1, body.format)
    audit.create(ctx, TicketPrintLog, action="print", ticket_id=w.id, printed_by=ctx.user.id,
                 reprint_reason=body.reprint_reason, copy_no=prior + 1)
    ctx.db.commit()
    return out


# ------------------------------------------------------------------ corrections / cancel
@router.post("/weighments/{wid}/corrections", status_code=201)
def request_correction(wid: str, body: CorrectionIn, ctx: Ctx = Depends(require("weighment.request_correction"))):
    w = get_weighment(ctx, wid)
    if w.status == "cancelled":
        raise HTTPException(409, "Ticket is already cancelled")
    if body.request_type == "correction":
        bad = set(body.proposed_changes or {}) - EDITABLE_FIELDS
        if not body.proposed_changes or bad:
            raise HTTPException(422, f"proposed_changes must use only: {sorted(EDITABLE_FIELDS)}"
                                     " (weights can never be edited; cancel and re-weigh instead)")
    pending = ctx.db.scalar(select(func.count()).select_from(TicketCorrectionRequest).where(
        TicketCorrectionRequest.ticket_id == w.id, TicketCorrectionRequest.status == "pending"))
    if pending:
        raise HTTPException(409, "A request is already pending for this ticket")
    r = audit.create(ctx, TicketCorrectionRequest, action="correction_requested", ticket_id=w.id,
                     request_type=body.request_type, requested_by=ctx.user.id, reason=body.reason,
                     proposed_changes=body.proposed_changes)
    ctx.db.commit()
    return audit.snapshot(r)


@router.get("/corrections")
def list_corrections(status: Optional[str] = "pending", ctx: Ctx = Depends(require("weighment.approve"))):
    stmt = select(TicketCorrectionRequest, Weighment.ticket_no).join(
        Weighment, Weighment.id == TicketCorrectionRequest.ticket_id).where(
        TicketCorrectionRequest.tenant_id == ctx.tenant_id, TicketCorrectionRequest.site_id == ctx.site_id)
    if status:
        stmt = stmt.where(TicketCorrectionRequest.status == status)
    rows = ctx.db.execute(stmt.order_by(TicketCorrectionRequest.created_at.desc())).all()
    who = names(ctx.db, User, [r.requested_by for r, _ in rows], "full_name")
    return [audit.snapshot(r) | {"ticket_no": t, "requested_by_name": who.get(r.requested_by, "")} for r, t in rows]


def _cancel(ctx: Ctx, w: Weighment, reason: str):
    old = audit.snapshot(w)
    w.status, w.cancel_reason, w.cancelled_by, w.cancelled_at = "cancelled", reason, ctx.user.id, utcnow()
    w.sync_status = "pending"
    flag(w, "cancelled")
    stock_service.reverse_weighment_dispatch(ctx, w, local_today(ctx))
    audit.record(ctx, "cancel", w, old=old)


def _load_request(ctx: Ctx, rid: str) -> TicketCorrectionRequest:
    r = ctx.db.get(TicketCorrectionRequest, rid)
    if not r or r.tenant_id != ctx.tenant_id or r.site_id != ctx.site_id:
        raise HTTPException(404, "Request not found")
    if r.status != "pending":
        raise HTTPException(409, f"Request already {r.status}")
    if r.requested_by == ctx.user.id and "owner" not in ctx.roles:
        raise HTTPException(403, "You cannot approve your own request")
    return r


@router.post("/corrections/{rid}/approve")
def approve(rid: str, body: DecisionIn, ctx: Ctx = Depends(require("weighment.approve"))):
    r = _load_request(ctx, rid)
    w = ctx.db.get(Weighment, r.ticket_id)
    if w.status == "cancelled":
        raise HTTPException(409, "Ticket is already cancelled")
    if r.request_type == "cancel":
        _cancel(ctx, w, r.reason)
    else:
        ch = {k: v for k, v in (r.proposed_changes or {}).items() if k in EDITABLE_FIELDS}
        for k, Model in (("customer_id", Customer), ("material_id", Material), ("driver_id", Driver),
                         ("destination_id", Destination), ("stockyard_id", Stockyard), ("vehicle_id", Vehicle)):
            if ch.get(k):
                o = master(ctx, Model, ch[k], k)
                if k == "vehicle_id":
                    ch["vehicle_no"] = o.number
        audit.update(ctx, w, ch, action="correction_applied")
    audit.update(ctx, r, {"status": "approved", "approved_by": ctx.user.id, "decided_at": utcnow(),
                          "decision_note": body.note}, action="correction_approved")
    ctx.db.commit()
    excel_store.sync_site_workbook_safe(ctx.db, ctx.tenant_id, ctx.site_id)
    return audit.snapshot(r)


@router.post("/corrections/{rid}/reject")
def reject(rid: str, body: DecisionIn, ctx: Ctx = Depends(require("weighment.approve"))):
    r = _load_request(ctx, rid)
    audit.update(ctx, r, {"status": "rejected", "approved_by": ctx.user.id, "decided_at": utcnow(),
                          "decision_note": body.note}, action="correction_rejected")
    ctx.db.commit()
    return audit.snapshot(r)


@router.post("/weighments/{wid}/cancel")
def cancel_direct(wid: str, body: CancelIn, ctx: Ctx = Depends(require("weighment.approve"))):
    w = get_weighment(ctx, wid)
    if w.status == "cancelled":
        raise HTTPException(409, "Ticket is already cancelled")
    _cancel(ctx, w, body.reason)
    ctx.db.commit()
    excel_store.sync_site_workbook_safe(ctx.db, ctx.tenant_id, ctx.site_id)
    return audit.snapshot(w)
