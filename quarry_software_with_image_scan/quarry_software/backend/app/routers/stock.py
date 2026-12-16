"""Phase 3: Stock ledger, transfers, adjustments, crusher production, downtime, electricity."""
import io
from datetime import date, datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from sqlalchemy import select

from .. import audit
from ..deps import Ctx, require
from ..models import (DowntimeLog, ElectricityReading, Equipment, Material, ProductionEntry,
                      ProductionOutput, StockAdjustment, StockLedger, Stockyard, User, utcnow)
from ..schemas import (DecisionIn, DowntimeCreate, ElectricityCreate, ProductionCreate,
                       StockAdjustmentIn, StockOpeningIn, StockTransferIn)
from ..services import excel_store, stock_service
from .weighbridge import local_today, master, names, site_of

router = APIRouter(tags=["stock-production"])


# ================================================================== Stock
@router.get("/stock/summary")
def stock_summary(ctx: Ctx = Depends(require("stock.read"))):
    return stock_service.stock_summary_rows(ctx.db, ctx.tenant_id, ctx.site_id)


@router.get("/stock/ledger")
def stock_ledger(material_id: Optional[str] = None, stockyard_id: Optional[str] = None,
                 txn_type: Optional[str] = None, date_from: Optional[date] = None,
                 date_to: Optional[date] = None, limit: int = Query(200, le=500),
                 ctx: Ctx = Depends(require("stock.read"))):
    stmt = select(StockLedger).where(StockLedger.tenant_id == ctx.tenant_id, StockLedger.site_id == ctx.site_id)
    if material_id:
        stmt = stmt.where(StockLedger.material_id == material_id)
    if stockyard_id:
        stmt = stmt.where(StockLedger.stockyard_id == stockyard_id)
    if txn_type:
        stmt = stmt.where(StockLedger.txn_type == txn_type)
    if date_from:
        stmt = stmt.where(StockLedger.txn_date >= date_from)
    if date_to:
        stmt = stmt.where(StockLedger.txn_date <= date_to)
    rows = ctx.db.execute(stmt.order_by(StockLedger.txn_date.desc(), StockLedger.created_at.desc()).limit(limit)).scalars().all()
    mn = names(ctx.db, Material, [r.material_id for r in rows])
    yn = names(ctx.db, Stockyard, [r.stockyard_id for r in rows])
    return [audit.snapshot(r) | {"material_name": mn.get(r.material_id, ""), "stockyard_name": yn.get(r.stockyard_id, "")}
            for r in rows]


@router.post("/stock/opening", status_code=201)
def add_opening_stock(body: StockOpeningIn, ctx: Ctx = Depends(require("stock.write"))):
    mat = master(ctx, Material, body.material_id, "Material")
    yard = master(ctx, Stockyard, body.stockyard_id, "Stockyard")
    row = audit.create(
        ctx, StockLedger, action="stock_opening",
        material_id=mat.id, stockyard_id=yard.id, txn_type="opening",
        qty_tonnes=round(body.qty_tonnes, 3), txn_date=body.txn_date or local_today(ctx),
        remarks=body.remarks or "Opening stock",
    )
    ctx.db.commit()
    excel_store.sync_site_workbook_safe(ctx.db, ctx.tenant_id, ctx.site_id)
    return audit.snapshot(row)


@router.post("/stock/transfer", status_code=201)
def transfer_stock(body: StockTransferIn, ctx: Ctx = Depends(require("stock.write"))):
    if body.from_stockyard_id == body.to_stockyard_id:
        raise HTTPException(422, "Source and destination stockyard must be different")
    mat = master(ctx, Material, body.material_id, "Material")
    y_from = master(ctx, Stockyard, body.from_stockyard_id, "From Stockyard")
    y_to = master(ctx, Stockyard, body.to_stockyard_id, "To Stockyard")
    d = body.txn_date or local_today(ctx)
    qty = round(body.qty_tonnes, 3)
    out_row = audit.create(
        ctx, StockLedger, action="stock_transfer_out",
        material_id=mat.id, stockyard_id=y_from.id, txn_type="transfer",
        qty_tonnes=-qty, txn_date=d, remarks=body.remarks or f"Transfer to {y_to.name}",
    )
    in_row = audit.create(
        ctx, StockLedger, action="stock_transfer_in",
        material_id=mat.id, stockyard_id=y_to.id, txn_type="transfer",
        qty_tonnes=qty, ref_id=out_row.id, txn_date=d, remarks=body.remarks or f"Transfer from {y_from.name}",
    )
    ctx.db.commit()
    excel_store.sync_site_workbook_safe(ctx.db, ctx.tenant_id, ctx.site_id)
    return {"out": audit.snapshot(out_row), "in": audit.snapshot(in_row)}


@router.get("/stock/adjustments")
def list_adjustments(status: Optional[str] = None, ctx: Ctx = Depends(require("stock.read"))):
    stmt = select(StockAdjustment).where(StockAdjustment.tenant_id == ctx.tenant_id,
                                         StockAdjustment.site_id == ctx.site_id)
    if status:
        stmt = stmt.where(StockAdjustment.status == status)
    rows = ctx.db.execute(stmt.order_by(StockAdjustment.created_at.desc())).scalars().all()
    mn = names(ctx.db, Material, [r.material_id for r in rows])
    yn = names(ctx.db, Stockyard, [r.stockyard_id for r in rows])
    un = names(ctx.db, User, [r.requested_by for r in rows], "full_name")
    return [audit.snapshot(r) | {"material_name": mn.get(r.material_id, ""), "stockyard_name": yn.get(r.stockyard_id, ""),
                                  "requested_by_name": un.get(r.requested_by, "")} for r in rows]


@router.post("/stock/adjustments", status_code=201)
def request_adjustment(body: StockAdjustmentIn, ctx: Ctx = Depends(require("stock.write"))):
    mat = master(ctx, Material, body.material_id, "Material")
    yard = master(ctx, Stockyard, body.stockyard_id, "Stockyard")
    adj = audit.create(
        ctx, StockAdjustment, action="stock_adjustment_requested",
        adj_date=body.adj_date or local_today(ctx), material_id=mat.id, stockyard_id=yard.id,
        qty_diff_tonnes=round(body.qty_diff_tonnes, 3), reason=body.reason,
        requested_by=ctx.user.id, status="pending",
    )
    ctx.db.commit()
    return audit.snapshot(adj)


def _load_adj(ctx: Ctx, aid: str) -> StockAdjustment:
    adj = ctx.db.get(StockAdjustment, aid)
    if not adj or adj.tenant_id != ctx.tenant_id or adj.site_id != ctx.site_id:
        raise HTTPException(404, "Adjustment not found")
    if adj.status != "pending":
        raise HTTPException(409, f"Adjustment already {adj.status}")
    if adj.requested_by == ctx.user.id and "owner" not in ctx.roles:
        raise HTTPException(403, "You cannot approve your own stock adjustment")
    return adj


@router.post("/stock/adjustments/{aid}/approve")
def approve_adjustment(aid: str, body: DecisionIn, ctx: Ctx = Depends(require("stock.approve"))):
    adj = _load_adj(ctx, aid)
    audit.create(
        ctx, StockLedger, action="stock_adjustment_posted",
        material_id=adj.material_id, stockyard_id=adj.stockyard_id, txn_type="adjustment",
        qty_tonnes=float(adj.qty_diff_tonnes), ref_id=adj.id, txn_date=adj.adj_date,
        remarks=f"Adj approved: {adj.reason}",
    )
    audit.update(ctx, adj, {
        "status": "approved", "approved_by": ctx.user.id,
        "decided_at": utcnow(), "decision_note": body.note,
    }, action="stock_adjustment_approved")
    ctx.db.commit()
    excel_store.sync_site_workbook_safe(ctx.db, ctx.tenant_id, ctx.site_id)
    return audit.snapshot(adj)


@router.post("/stock/adjustments/{aid}/reject")
def reject_adjustment(aid: str, body: DecisionIn, ctx: Ctx = Depends(require("stock.approve"))):
    adj = _load_adj(ctx, aid)
    audit.update(ctx, adj, {
        "status": "rejected", "approved_by": ctx.user.id,
        "decided_at": utcnow(), "decision_note": body.note,
    }, action="stock_adjustment_rejected")
    ctx.db.commit()
    return audit.snapshot(adj)


@router.get("/stock/reconciliation")
def stock_reconciliation(date_from: Optional[date] = None, date_to: Optional[date] = None,
                         format: str = Query("json", pattern="^(json|xlsx)$"),
                         ctx: Ctx = Depends(require("stock.read", "report.view"))):
    d1 = date_from or local_today(ctx)
    d2 = date_to or local_today(ctx)
    rows = stock_service.reconciliation_rows(ctx.db, ctx.tenant_id, ctx.site_id, d1, d2)
    rep = {"date_from": d1.isoformat(), "date_to": d2.isoformat(), "site": site_of(ctx).name, "materials": rows}
    if format == "xlsx":
        from openpyxl import Workbook
        from openpyxl.styles import Font
        wb = Workbook(); ws = wb.active; ws.title = "Stock Reconciliation"
        ws.append([f"Stock Reconciliation - {rep['site']} ({d1} to {d2})"]); ws["A1"].font = Font(bold=True, size=13)
        ws.append(["Code", "Material", "Opening (t)", "Production (t)", "Dispatch (t)", "Adjustment (t)", "Transfer (t)", "Closing (t)"])
        for c in ws[2]:
            c.font = Font(bold=True)
        for r in rows:
            ws.append([r["material_code"], r["material_name"], r["opening"], r["production"],
                       r["dispatch"], r["adjustment"], r["transfer"], r["closing"]])
        for col in ws.columns:
            ws.column_dimensions[col[0].column_letter].width = 16
        buf = io.BytesIO(); wb.save(buf)
        return Response(buf.getvalue(),
                        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": f'attachment; filename="stock-reconciliation-{d1}-{d2}.xlsx"'})
    return rep


# ================================================================ Production
@router.get("/production")
def list_production(date_from: Optional[date] = None, date_to: Optional[date] = None,
                    status: Optional[str] = None, limit: int = Query(100, le=500),
                    ctx: Ctx = Depends(require("stock.read"))):
    stmt = select(ProductionEntry).where(ProductionEntry.tenant_id == ctx.tenant_id,
                                         ProductionEntry.site_id == ctx.site_id)
    if date_from:
        stmt = stmt.where(ProductionEntry.prod_date >= date_from)
    if date_to:
        stmt = stmt.where(ProductionEntry.prod_date <= date_to)
    if status:
        stmt = stmt.where(ProductionEntry.status == status)
    entries = ctx.db.execute(stmt.order_by(ProductionEntry.prod_date.desc(), ProductionEntry.created_at.desc()).limit(limit)).scalars().all()
    if not entries:
        return []
    outs = ctx.db.execute(select(ProductionOutput).where(ProductionOutput.production_entry_id.in_([e.id for e in entries]))).scalars().all()
    mn = names(ctx.db, Material, [o.material_id for o in outs])
    yn = names(ctx.db, Stockyard, [e.stockyard_id for e in entries])
    by_e: dict[str, list] = {}
    for o in outs:
        by_e.setdefault(o.production_entry_id, []).append(audit.snapshot(o) | {"material_name": mn.get(o.material_id, "")})
    return [audit.snapshot(e) | {"stockyard_name": yn.get(e.stockyard_id, ""), "outputs": by_e.get(e.id, [])}
            for e in entries]


@router.post("/production", status_code=201)
def create_production(body: ProductionCreate, ctx: Ctx = Depends(require("stock.write"))):
    yard = master(ctx, Stockyard, body.stockyard_id, "Stockyard")
    pdate = body.prod_date or local_today(ctx)
    tot_out = round(sum(o.qty_tonnes for o in body.outputs), 3)
    fed = round(body.raw_material_fed_tonnes, 3)
    yield_pct = round((tot_out / fed) * 100.0, 2) if fed > 0 else 0.0

    entry = audit.create(
        ctx, ProductionEntry, action="production_created",
        prod_date=pdate, shift=body.shift, stockyard_id=yard.id,
        raw_material_fed_tonnes=fed, crusher_run_hours=body.crusher_run_hours,
        total_output_tonnes=tot_out, yield_pct=yield_pct, remarks=body.remarks, status="posted",
    )
    out_rows = []
    for o in body.outputs:
        mat = master(ctx, Material, o.material_id, "Material")
        oyard = master(ctx, Stockyard, o.stockyard_id, "Output Stockyard") if o.stockyard_id else yard
        yp = round((o.qty_tonnes / fed) * 100.0, 2) if fed > 0 else 0.0
        po = audit.create(
            ctx, ProductionOutput, action="production_output",
            production_entry_id=entry.id, material_id=mat.id, stockyard_id=oyard.id,
            qty_tonnes=round(o.qty_tonnes, 3), yield_pct=yp,
        )
        audit.create(
            ctx, StockLedger, action="stock_production",
            material_id=mat.id, stockyard_id=oyard.id, txn_type="production",
            qty_tonnes=round(o.qty_tonnes, 3), ref_id=entry.id, txn_date=pdate,
            remarks=f"Production {body.shift}",
        )
        out_rows.append(audit.snapshot(po) | {"material_name": mat.name})

    ctx.db.commit()
    excel_store.sync_site_workbook_safe(ctx.db, ctx.tenant_id, ctx.site_id)
    return audit.snapshot(entry) | {"stockyard_name": yard.name, "outputs": out_rows}


@router.post("/production/{pid}/cancel")
def cancel_production(pid: str, reason: str = Query(..., min_length=5), ctx: Ctx = Depends(require("stock.approve"))):
    entry = ctx.db.get(ProductionEntry, pid)
    if not entry or entry.tenant_id != ctx.tenant_id or entry.site_id != ctx.site_id:
        raise HTTPException(404, "Production entry not found")
    if entry.status == "cancelled":
        raise HTTPException(409, "Production entry already cancelled")
    outs = ctx.db.execute(select(ProductionOutput).where(ProductionOutput.production_entry_id == entry.id)).scalars().all()
    for o in outs:
        audit.create(
            ctx, StockLedger, action="stock_production_cancel",
            material_id=o.material_id, stockyard_id=o.stockyard_id, txn_type="adjustment",
            qty_tonnes=-float(o.qty_tonnes), ref_id=entry.id, txn_date=entry.prod_date,
            remarks=f"Cancelled production: {reason}",
        )
    audit.update(ctx, entry, {
        "status": "cancelled", "cancel_reason": reason,
        "cancelled_by": ctx.user.id, "cancelled_at": utcnow(),
    }, action="production_cancel")
    ctx.db.commit()
    excel_store.sync_site_workbook_safe(ctx.db, ctx.tenant_id, ctx.site_id)
    return audit.snapshot(entry)


# ========================================================= Downtime & Electricity
@router.get("/downtime")
def list_downtime(date_from: Optional[date] = None, date_to: Optional[date] = None,
                  ctx: Ctx = Depends(require("stock.read"))):
    stmt = select(DowntimeLog).where(DowntimeLog.tenant_id == ctx.tenant_id, DowntimeLog.site_id == ctx.site_id)
    if date_from:
        stmt = stmt.where(DowntimeLog.log_date >= date_from)
    if date_to:
        stmt = stmt.where(DowntimeLog.log_date <= date_to)
    rows = ctx.db.execute(stmt.order_by(DowntimeLog.log_date.desc(), DowntimeLog.start_time.desc())).scalars().all()
    en = names(ctx.db, Equipment, [r.equipment_id for r in rows])
    return [audit.snapshot(r) | {"equipment_name": en.get(r.equipment_id, "")} for r in rows]


@router.post("/downtime", status_code=201)
def create_downtime(body: DowntimeCreate, ctx: Ctx = Depends(require("stock.write"))):
    if body.equipment_id:
        master(ctx, Equipment, body.equipment_id, "Equipment")
    try:
        st = datetime.fromisoformat(body.start_time)
        en = datetime.fromisoformat(body.end_time)
    except ValueError:
        raise HTTPException(422, "start_time and end_time must be valid ISO datetimes")
    if en <= st:
        raise HTTPException(422, "end_time must be after start_time")
    mins = int(round((en - st).total_seconds() / 60.0))
    row = audit.create(
        ctx, DowntimeLog, action="downtime_logged",
        log_date=body.log_date or st.date(), equipment_id=body.equipment_id,
        start_time=st, end_time=en, duration_minutes=mins, reason=body.reason, remarks=body.remarks,
    )
    ctx.db.commit()
    return audit.snapshot(row)


@router.get("/electricity")
def list_electricity(date_from: Optional[date] = None, date_to: Optional[date] = None,
                     ctx: Ctx = Depends(require("stock.read"))):
    stmt = select(ElectricityReading).where(ElectricityReading.tenant_id == ctx.tenant_id,
                                            ElectricityReading.site_id == ctx.site_id)
    if date_from:
        stmt = stmt.where(ElectricityReading.reading_date >= date_from)
    if date_to:
        stmt = stmt.where(ElectricityReading.reading_date <= date_to)
    rows = ctx.db.execute(stmt.order_by(ElectricityReading.reading_date.desc(), ElectricityReading.created_at.desc())).scalars().all()
    # Attach daily production tonnes & units/tonne
    prod_rows = ctx.db.execute(
        select(ProductionEntry.prod_date, ProductionEntry.total_output_tonnes).where(
            ProductionEntry.tenant_id == ctx.tenant_id, ProductionEntry.site_id == ctx.site_id,
            ProductionEntry.status == "posted",
        )
    ).all()
    prod_by_day: dict[date, float] = {}
    for pd, tot in prod_rows:
        prod_by_day[pd] = prod_by_day.get(pd, 0.0) + float(tot)
    out = []
    for r in rows:
        t_day = prod_by_day.get(r.reading_date, 0.0)
        upt = round(float(r.units_consumed) / t_day, 2) if t_day > 0 and float(r.units_consumed) > 0 else None
        out.append(audit.snapshot(r) | {"produced_tonnes_day": round(t_day, 3), "units_per_tonne": upt})
    return out


@router.post("/electricity", status_code=201)
def create_electricity(body: ElectricityCreate, ctx: Ctx = Depends(require("stock.write"))):
    rdate = body.reading_date or local_today(ctx)
    prev = ctx.db.execute(
        select(ElectricityReading).where(
            ElectricityReading.tenant_id == ctx.tenant_id,
            ElectricityReading.site_id == ctx.site_id,
            ElectricityReading.meter_name == body.meter_name,
        ).order_by(ElectricityReading.reading_date.desc(), ElectricityReading.created_at.desc())
    ).scalars().first()
    prev_val = float(prev.meter_reading) if prev else None
    if prev_val is not None and body.meter_reading < prev_val:
        raise HTTPException(422, f"Meter reading ({body.meter_reading}) cannot be less than previous ({prev_val})")
    units = round(body.meter_reading - prev_val, 2) if prev_val is not None else 0.0
    row = audit.create(
        ctx, ElectricityReading, action="electricity_logged",
        reading_date=rdate, meter_name=body.meter_name, meter_reading=body.meter_reading,
        previous_reading=prev_val, units_consumed=units, remarks=body.remarks,
    )
    ctx.db.commit()
    return audit.snapshot(row)
