"""Phase 3: Equipment master, Fuel tanks, Fuel purchases, Fuel issues & efficiency."""
import io
from collections import defaultdict
from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from .. import audit
from ..deps import Ctx, require
from ..models import Equipment, FuelIssue, FuelPurchase, FuelTank, User, Vehicle, Weighment, utcnow
from ..schemas import (CancelIn, EquipmentIn, EquipmentUpd, FuelIssueCreate,
                       FuelPurchaseCreate, FuelTankIn)
from ..services import excel_store
from .weighbridge import get_setting, local_today, master, names, site_of

router = APIRouter(tags=["fuel"])


# ================================================================ Equipment
@router.get("/equipment")
def list_equipment(status: Optional[str] = None, ctx: Ctx = Depends(require("master.read"))):
    stmt = select(Equipment).where(Equipment.tenant_id == ctx.tenant_id, Equipment.site_id == ctx.site_id)
    if status:
        stmt = stmt.where(Equipment.status == status)
    return [audit.snapshot(r) for r in ctx.db.execute(stmt.order_by(Equipment.code)).scalars()]


@router.post("/equipment", status_code=201)
def create_equipment(body: EquipmentIn, ctx: Ctx = Depends(require("fuel.write", "stock.write", "master.write"))):
    try:
        eq = audit.create(ctx, Equipment, **body.model_dump())
        ctx.db.commit()
    except IntegrityError:
        ctx.db.rollback()
        raise HTTPException(409, "Equipment code already exists")
    return audit.snapshot(eq)


@router.patch("/equipment/{eid}")
def update_equipment(eid: str, body: EquipmentUpd,
                     ctx: Ctx = Depends(require("fuel.write", "stock.write", "master.write"))):
    eq = ctx.db.get(Equipment, eid)
    if not eq or eq.tenant_id != ctx.tenant_id:
        raise HTTPException(404, "Equipment not found")
    audit.update(ctx, eq, body.model_dump(exclude_unset=True))
    ctx.db.commit()
    return audit.snapshot(eq)


# ================================================================ Fuel Tanks
@router.get("/fuel/tanks")
def list_tanks(ctx: Ctx = Depends(require("fuel.read"))):
    rows = ctx.db.execute(
        select(FuelTank).where(FuelTank.tenant_id == ctx.tenant_id, FuelTank.site_id == ctx.site_id)
        .order_by(FuelTank.name)
    ).scalars().all()
    return [audit.snapshot(r) | {"is_low": float(r.current_stock_litres) <= float(r.low_level_litres)} for r in rows]


@router.post("/fuel/tanks", status_code=201)
def create_tank(body: FuelTankIn, ctx: Ctx = Depends(require("fuel.write"))):
    if body.current_stock_litres > body.capacity_litres:
        raise HTTPException(422, "Current stock cannot exceed tank capacity")
    t = audit.create(ctx, FuelTank, **body.model_dump())
    ctx.db.commit()
    excel_store.sync_site_workbook_safe(ctx.db, ctx.tenant_id, ctx.site_id)
    return audit.snapshot(t)


# ============================================================= Fuel Purchases
@router.get("/fuel/purchases")
def list_purchases(tank_id: Optional[str] = None, date_from: Optional[date] = None,
                   date_to: Optional[date] = None, limit: int = Query(100, le=500),
                   ctx: Ctx = Depends(require("fuel.read"))):
    stmt = select(FuelPurchase).where(FuelPurchase.tenant_id == ctx.tenant_id, FuelPurchase.site_id == ctx.site_id)
    if tank_id:
        stmt = stmt.where(FuelPurchase.tank_id == tank_id)
    if date_from:
        stmt = stmt.where(FuelPurchase.purchase_date >= date_from)
    if date_to:
        stmt = stmt.where(FuelPurchase.purchase_date <= date_to)
    rows = ctx.db.execute(stmt.order_by(FuelPurchase.purchase_date.desc(), FuelPurchase.created_at.desc()).limit(limit)).scalars().all()
    tn = names(ctx.db, FuelTank, [r.tank_id for r in rows])
    return [audit.snapshot(r) | {"tank_name": tn.get(r.tank_id, "")} for r in rows]


@router.post("/fuel/purchases", status_code=201)
def create_purchase(body: FuelPurchaseCreate, ctx: Ctx = Depends(require("fuel.write"))):
    tank = master(ctx, FuelTank, body.tank_id, "Fuel Tank")
    new_stk = round(float(tank.current_stock_litres) + body.litres, 2)
    if new_stk > float(tank.capacity_litres):
        raise HTTPException(422, f"Tank capacity ({float(tank.capacity_litres)} L) exceeded (would be {new_stk} L)")
    pdate = body.purchase_date or local_today(ctx)
    tot = round(body.litres * body.rate_per_litre, 2)
    p = audit.create(
        ctx, FuelPurchase, action="fuel_purchase",
        tank_id=tank.id, purchase_date=pdate, supplier_name=body.supplier_name,
        invoice_no=body.invoice_no, litres=round(body.litres, 2),
        rate_per_litre=round(body.rate_per_litre, 2), total_amount=tot,
        remarks=body.remarks, status="posted",
    )
    audit.update(ctx, tank, {"current_stock_litres": new_stk}, action="tank_stock_in")
    ctx.db.commit()
    excel_store.sync_site_workbook_safe(ctx.db, ctx.tenant_id, ctx.site_id)
    return audit.snapshot(p) | {"tank_name": tank.name, "tank_stock_litres": new_stk}


@router.post("/fuel/purchases/{pid}/cancel")
def cancel_purchase(pid: str, body: CancelIn, ctx: Ctx = Depends(require("fuel.approve"))):
    p = ctx.db.get(FuelPurchase, pid)
    if not p or p.tenant_id != ctx.tenant_id or p.site_id != ctx.site_id:
        raise HTTPException(404, "Purchase not found")
    if p.status == "cancelled":
        raise HTTPException(409, "Purchase already cancelled")
    tank = ctx.db.get(FuelTank, p.tank_id)
    if float(tank.current_stock_litres) < float(p.litres):
        raise HTTPException(409, "Cannot cancel purchase: fuel has already been issued from the tank")
    audit.update(ctx, tank, {"current_stock_litres": round(float(tank.current_stock_litres) - float(p.litres), 2)},
                 action="tank_stock_reverse")
    audit.update(ctx, p, {
        "status": "cancelled", "cancel_reason": body.reason,
        "cancelled_by": ctx.user.id, "cancelled_at": utcnow(),
    }, action="fuel_purchase_cancel")
    ctx.db.commit()
    excel_store.sync_site_workbook_safe(ctx.db, ctx.tenant_id, ctx.site_id)
    return audit.snapshot(p)


# ================================================================ Fuel Issues
@router.get("/fuel/issues")
def list_issues(tank_id: Optional[str] = None, vehicle_id: Optional[str] = None,
                equipment_id: Optional[str] = None, abnormal_only: bool = False,
                date_from: Optional[date] = None, date_to: Optional[date] = None,
                limit: int = Query(100, le=500), ctx: Ctx = Depends(require("fuel.read"))):
    stmt = select(FuelIssue).where(FuelIssue.tenant_id == ctx.tenant_id, FuelIssue.site_id == ctx.site_id)
    if tank_id:
        stmt = stmt.where(FuelIssue.tank_id == tank_id)
    if vehicle_id:
        stmt = stmt.where(FuelIssue.vehicle_id == vehicle_id)
    if equipment_id:
        stmt = stmt.where(FuelIssue.equipment_id == equipment_id)
    if abnormal_only:
        stmt = stmt.where(FuelIssue.is_abnormal.is_(True))
    if date_from:
        stmt = stmt.where(FuelIssue.issue_date >= date_from)
    if date_to:
        stmt = stmt.where(FuelIssue.issue_date <= date_to)
    rows = ctx.db.execute(stmt.order_by(FuelIssue.issue_date.desc(), FuelIssue.created_at.desc()).limit(limit)).scalars().all()
    tn = names(ctx.db, FuelTank, [r.tank_id for r in rows])
    vn = names(ctx.db, Vehicle, [r.vehicle_id for r in rows], "number")
    en = names(ctx.db, Equipment, [r.equipment_id for r in rows])
    un = names(ctx.db, User, [r.issued_by for r in rows], "full_name")
    return [
        audit.snapshot(r) | {
            "tank_name": tn.get(r.tank_id, ""),
            "vehicle_no": vn.get(r.vehicle_id, ""),
            "equipment_name": en.get(r.equipment_id, ""),
            "issued_by_name": un.get(r.issued_by, ""),
        }
        for r in rows
    ]


@router.post("/fuel/issues", status_code=201)
def create_issue(body: FuelIssueCreate, ctx: Ctx = Depends(require("fuel.write"))):
    if bool(body.vehicle_id) == bool(body.equipment_id):
        raise HTTPException(422, "Provide exactly one of vehicle_id or equipment_id")
    tank = master(ctx, FuelTank, body.tank_id, "Fuel Tank")
    if float(tank.current_stock_litres) < body.litres:
        raise HTTPException(422, f"Insufficient fuel in {tank.name}: {float(tank.current_stock_litres):.2f} L available")

    veh = master(ctx, Vehicle, body.vehicle_id, "Vehicle") if body.vehicle_id else None
    eq = master(ctx, Equipment, body.equipment_id, "Equipment") if body.equipment_id else None
    idate = body.issue_date or local_today(ctx)

    # Check previous meter reading
    prev_q = select(FuelIssue).where(
        FuelIssue.tenant_id == ctx.tenant_id,
        FuelIssue.status == "posted",
        FuelIssue.meter_reading.is_not(None),
    )
    prev_q = prev_q.where(FuelIssue.vehicle_id == veh.id) if veh else prev_q.where(FuelIssue.equipment_id == eq.id)
    prev = ctx.db.execute(prev_q.order_by(FuelIssue.issue_date.desc(), FuelIssue.created_at.desc())).scalars().first()
    prev_meter = float(prev.meter_reading) if prev else (float(eq.hour_meter) if eq and float(eq.hour_meter) > 0 else None)

    eff_val = None
    eff_unit = None
    is_abn = False
    abn_reasons = []

    max_litres = float(get_setting(ctx, "fuel.max_issue_litres", 300))
    if body.litres > max_litres:
        is_abn = True
        abn_reasons.append(f"Single issue {body.litres:.1f} L > limit {max_litres:.0f} L")

    if body.meter_reading is not None and prev_meter is not None:
        if body.meter_reading < prev_meter:
            raise HTTPException(422, f"Meter reading ({body.meter_reading}) cannot be less than previous ({prev_meter})")
        delta = round(body.meter_reading - prev_meter, 2)
        if delta > 0:
            if veh:
                eff_val = round(delta / body.litres, 2)
                eff_unit = "km/L"
                min_kmpl = float(get_setting(ctx, "fuel.min_vehicle_kmpl", 1.5))
                if eff_val < min_kmpl:
                    is_abn = True
                    abn_reasons.append(f"Low mileage {eff_val} km/L (< {min_kmpl})")
            else:
                eff_val = round(body.litres / delta, 2)
                eff_unit = "L/hr"
                if eq and eq.normal_lph and eff_val > float(eq.normal_lph) * 1.35:
                    is_abn = True
                    abn_reasons.append(f"High burn {eff_val} L/hr (normal {float(eq.normal_lph)} L/hr)")

    issue = audit.create(
        ctx, FuelIssue, action="fuel_issue",
        tank_id=tank.id, issue_date=idate, vehicle_id=veh.id if veh else None,
        equipment_id=eq.id if eq else None, litres=round(body.litres, 2),
        meter_reading=body.meter_reading, prev_meter_reading=prev_meter,
        efficiency_value=eff_val, efficiency_unit=eff_unit,
        is_abnormal=is_abn, abnormal_reason="; ".join(abn_reasons) if abn_reasons else None,
        issued_by=ctx.user.id, remarks=body.remarks, status="posted",
    )
    new_stk = round(float(tank.current_stock_litres) - body.litres, 2)
    audit.update(ctx, tank, {"current_stock_litres": new_stk}, action="tank_stock_out")
    if eq and body.meter_reading is not None and body.meter_reading > float(eq.hour_meter or 0):
        audit.update(ctx, eq, {"hour_meter": body.meter_reading}, action="equipment_meter_update")
    ctx.db.commit()
    excel_store.sync_site_workbook_safe(ctx.db, ctx.tenant_id, ctx.site_id)
    return audit.snapshot(issue) | {
        "tank_name": tank.name, "tank_stock_litres": new_stk,
        "vehicle_no": veh.number if veh else "", "equipment_name": eq.name if eq else "",
    }


@router.post("/fuel/issues/{iid}/cancel")
def cancel_issue(iid: str, body: CancelIn, ctx: Ctx = Depends(require("fuel.approve"))):
    issue = ctx.db.get(FuelIssue, iid)
    if not issue or issue.tenant_id != ctx.tenant_id or issue.site_id != ctx.site_id:
        raise HTTPException(404, "Fuel issue not found")
    if issue.status == "cancelled":
        raise HTTPException(409, "Fuel issue already cancelled")
    tank = ctx.db.get(FuelTank, issue.tank_id)
    audit.update(ctx, tank, {"current_stock_litres": round(float(tank.current_stock_litres) + float(issue.litres), 2)},
                 action="tank_stock_reverse")
    audit.update(ctx, issue, {
        "status": "cancelled", "cancel_reason": body.reason,
        "cancelled_by": ctx.user.id, "cancelled_at": utcnow(),
    }, action="fuel_issue_cancel")
    ctx.db.commit()
    excel_store.sync_site_workbook_safe(ctx.db, ctx.tenant_id, ctx.site_id)
    return audit.snapshot(issue)


# =========================================================== Fuel Efficiency
@router.get("/fuel/efficiency")
def fuel_efficiency(date_from: Optional[date] = None, date_to: Optional[date] = None,
                    format: str = Query("json", pattern="^(json|xlsx)$"),
                    ctx: Ctx = Depends(require("fuel.read", "report.view"))):
    stmt = select(FuelIssue).where(
        FuelIssue.tenant_id == ctx.tenant_id, FuelIssue.site_id == ctx.site_id, FuelIssue.status == "posted"
    )
    if date_from:
        stmt = stmt.where(FuelIssue.issue_date >= date_from)
    if date_to:
        stmt = stmt.where(FuelIssue.issue_date <= date_to)
    issues = ctx.db.execute(stmt).scalars().all()
    vn = names(ctx.db, Vehicle, [i.vehicle_id for i in issues], "number")
    en = names(ctx.db, Equipment, [i.equipment_id for i in issues])

    # Trips per vehicle for L/trip
    w_q = select(Weighment.vehicle_id, func.count()).where(
        Weighment.tenant_id == ctx.tenant_id, Weighment.site_id == ctx.site_id, Weighment.status == "completed"
    ).group_by(Weighment.vehicle_id)
    trips_map = dict(ctx.db.execute(w_q).all())

    veh_agg = defaultdict(lambda: {"litres": 0.0, "effs": [], "abnormal": 0, "issues": 0})
    eq_agg = defaultdict(lambda: {"litres": 0.0, "effs": [], "abnormal": 0, "issues": 0})
    for i in issues:
        if i.vehicle_id:
            a = veh_agg[i.vehicle_id]
        elif i.equipment_id:
            a = eq_agg[i.equipment_id]
        else:
            continue
        a["litres"] += float(i.litres)
        a["issues"] += 1
        if i.is_abnormal:
            a["abnormal"] += 1
        if i.efficiency_value is not None:
            a["effs"].append(float(i.efficiency_value))

    vehicles_out = []
    for vid, a in veh_agg.items():
        trips = trips_map.get(vid, 0)
        vehicles_out.append({
            "vehicle_id": vid, "name": vn.get(vid, ""), "issues": a["issues"],
            "total_litres": round(a["litres"], 2),
            "avg_km_per_l": round(sum(a["effs"]) / len(a["effs"]), 2) if a["effs"] else None,
            "trips": trips, "litres_per_trip": round(a["litres"] / trips, 2) if trips else None,
            "abnormal_count": a["abnormal"],
        })
    equipment_out = []
    for eid, a in eq_agg.items():
        equipment_out.append({
            "equipment_id": eid, "name": en.get(eid, ""), "issues": a["issues"],
            "total_litres": round(a["litres"], 2),
            "avg_litres_per_hr": round(sum(a["effs"]) / len(a["effs"]), 2) if a["effs"] else None,
            "abnormal_count": a["abnormal"],
        })

    rep = {"site": site_of(ctx).name, "vehicles": vehicles_out, "equipment": equipment_out}
    if format == "xlsx":
        from openpyxl import Workbook
        from openpyxl.styles import Font
        wb = Workbook(); ws = wb.active; ws.title = "Fuel Efficiency"
        ws.append([f"Fuel Efficiency - {rep['site']}"]); ws["A1"].font = Font(bold=True, size=13)
        ws.append(["Category", "Asset", "Issues", "Total Litres", "Avg Efficiency", "Trips", "L/Trip", "Abnormal"])
        for c in ws[2]:
            c.font = Font(bold=True)
        for v in vehicles_out:
            ws.append(["Vehicle", v["name"], v["issues"], v["total_litres"], v["avg_km_per_l"],
                       v["trips"], v["litres_per_trip"], v["abnormal_count"]])
        for e in equipment_out:
            ws.append(["Equipment", e["name"], e["issues"], e["total_litres"], e["avg_litres_per_hr"],
                       "", "", e["abnormal_count"]])
        for col in ws.columns:
            ws.column_dimensions[col[0].column_letter].width = 16
        buf = io.BytesIO(); wb.save(buf)
        return Response(buf.getvalue(),
                        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": 'attachment; filename="fuel-efficiency.xlsx"'})
    return rep
