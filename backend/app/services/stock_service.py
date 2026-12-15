"""Stock ledger helpers: balance lookup, weighment dispatch deduction/reversal, reconciliation."""
from datetime import date, timedelta
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import audit
from ..models import Material, StockLedger, Stockyard, Weighment


def resolve_stockyard_id(db: Session, tenant_id: str, site_id: str, preferred_id: Optional[str] = None) -> Optional[str]:
    if preferred_id:
        return preferred_id
    yard = db.execute(
        select(Stockyard).where(
            Stockyard.tenant_id == tenant_id,
            Stockyard.site_id == site_id,
            Stockyard.status == "active",
        ).order_by(Stockyard.created_at)
    ).scalars().first()
    return yard.id if yard else None


def record_weighment_dispatch(ctx, w: Weighment, txn_date: date):
    """Deduct net tonnes from stock_ledger when a weighment completes (idempotent per weighment)."""
    if not w.material_id or not w.net_weight or w.net_weight <= 0:
        return None
    yard_id = resolve_stockyard_id(ctx.db, ctx.tenant_id, ctx.site_id, w.stockyard_id)
    if not yard_id:
        return None
    existing = ctx.db.execute(
        select(StockLedger.id).where(
            StockLedger.tenant_id == ctx.tenant_id,
            StockLedger.ref_id == w.id,
            StockLedger.txn_type == "dispatch",
        )
    ).first()
    if existing:
        return None
    tonnes = round(w.net_weight / 1000.0, 3)
    return audit.create(
        ctx, StockLedger, action="stock_dispatch",
        material_id=w.material_id, stockyard_id=yard_id,
        txn_type="dispatch", qty_tonnes=-tonnes, ref_id=w.id,
        txn_date=txn_date, remarks=f"Ticket {w.ticket_no} ({w.vehicle_no})",
    )


def reverse_weighment_dispatch(ctx, w: Weighment, txn_date: date):
    """Restore stock when a completed weighment is cancelled."""
    if not w.material_id or not w.net_weight or w.net_weight <= 0:
        return None
    disp = ctx.db.execute(
        select(StockLedger).where(
            StockLedger.tenant_id == ctx.tenant_id,
            StockLedger.ref_id == w.id,
            StockLedger.txn_type == "dispatch",
        )
    ).scalars().first()
    if not disp:
        return None
    already = ctx.db.execute(
        select(StockLedger.id).where(
            StockLedger.tenant_id == ctx.tenant_id,
            StockLedger.ref_id == w.id,
            StockLedger.txn_type == "dispatch_cancel",
        )
    ).first()
    if already:
        return None
    return audit.create(
        ctx, StockLedger, action="stock_dispatch_cancel",
        material_id=disp.material_id, stockyard_id=disp.stockyard_id,
        txn_type="dispatch_cancel", qty_tonnes=abs(float(disp.qty_tonnes)), ref_id=w.id,
        txn_date=txn_date, remarks=f"Cancelled {w.ticket_no}",
    )


def stock_summary_rows(db: Session, tenant_id: str, site_id: Optional[str]) -> list[dict]:
    mats = {m.id: m for m in db.execute(select(Material).where(Material.tenant_id == tenant_id)).scalars()}
    yards = {y.id: y for y in db.execute(select(Stockyard).where(Stockyard.tenant_id == tenant_id)).scalars()}
    q = (
        select(StockLedger.material_id, StockLedger.stockyard_id,
               func.coalesce(func.sum(StockLedger.qty_tonnes), 0))
        .where(StockLedger.tenant_id == tenant_id)
    )
    if site_id:
        q = q.where(StockLedger.site_id == site_id)
    q = q.group_by(StockLedger.material_id, StockLedger.stockyard_id)
    out = []
    for mid, yid, qty in db.execute(q).all():
        m = mats.get(mid)
        y = yards.get(yid)
        out.append({
            "material_id": mid,
            "material_code": m.code if m else "",
            "material_name": m.name if m else "",
            "stockyard_id": yid,
            "stockyard_name": y.name if y else "",
            "balance_tonnes": round(float(qty), 3),
        })
    return sorted(out, key=lambda r: (r["stockyard_name"], r["material_code"]))


def reconciliation_rows(db: Session, tenant_id: str, site_id: str, d_from: date, d_to: date) -> list[dict]:
    mats = list(db.execute(select(Material).where(Material.tenant_id == tenant_id, Material.status == "active")
                           .order_by(Material.code)).scalars())
    ledgers = db.execute(
        select(StockLedger).where(
            StockLedger.tenant_id == tenant_id,
            StockLedger.site_id == site_id,
            StockLedger.txn_date <= d_to,
        )
    ).scalars().all()

    by_mat: dict[str, dict[str, float]] = {
        m.id: {"opening": 0.0, "production": 0.0, "dispatch": 0.0, "adjustment": 0.0, "transfer": 0.0}
        for m in mats
    }
    for row in ledgers:
        b = by_mat.setdefault(row.material_id, {"opening": 0.0, "production": 0.0, "dispatch": 0.0, "adjustment": 0.0, "transfer": 0.0})
        q = float(row.qty_tonnes)
        if row.txn_date < d_from:
            b["opening"] += q
        else:
            if row.txn_type == "opening":
                b["opening"] += q
            elif row.txn_type == "production":
                b["production"] += q
            elif row.txn_type in ("dispatch", "dispatch_cancel"):
                b["dispatch"] += -q      # dispatch stored negative, dispatch_cancel positive
            elif row.txn_type == "adjustment":
                b["adjustment"] += q
            elif row.txn_type == "transfer":
                b["transfer"] += q

    out = []
    for m in mats:
        b = by_mat[m.id]
        closing = b["opening"] + b["production"] - b["dispatch"] + b["adjustment"] + b["transfer"]
        if any(abs(v) > 0.0001 for v in (*b.values(), closing)):
            out.append({
                "material_id": m.id, "material_code": m.code, "material_name": m.name,
                "opening": round(b["opening"], 3),
                "production": round(b["production"], 3),
                "dispatch": round(b["dispatch"], 3),
                "adjustment": round(b["adjustment"], 3),
                "transfer": round(b["transfer"], 3),
                "closing": round(closing, 3),
            })
    return out
