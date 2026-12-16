"""Rate lookup, customer exposure, and credit-limit enforcement."""
import time
from datetime import date
from decimal import Decimal
from typing import Optional

from fastapi import HTTPException
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from .. import audit
from ..deps import Ctx, user_perms
from ..models import Customer, Invoice, Material, RateCard, RateCardItem, User, Weighment
from ..security import verify_secret

_credit_pin_fails: dict[str, list[float]] = {}


def lookup_rate(db: Session, tenant_id: str, material_id: Optional[str],
                customer_id: Optional[str] = None, on: Optional[date] = None) -> tuple[Optional[float], Optional[str], Optional[str]]:
    if not material_id:
        return None, None, None
    d = on or date.today()
    stmt = (
        select(RateCardItem, RateCard)
        .join(RateCard, RateCard.id == RateCardItem.rate_card_id)
        .where(
            RateCard.tenant_id == tenant_id,
            RateCard.status == "active",
            RateCardItem.material_id == material_id,
            RateCardItem.effective_from <= d,
            or_(RateCardItem.effective_to.is_(None), RateCardItem.effective_to >= d),
        )
        .order_by(RateCardItem.effective_from.desc())
    )
    rows = db.execute(stmt).all()
    for item, card in rows:
        if customer_id and card.customer_id == customer_id:
            return float(item.rate), card.name, "customer"
    for item, card in rows:
        if card.customer_id is None:
            return float(item.rate), card.name, "default"
    return None, None, None


def estimate_weighment_amount(db: Session, tenant_id: str, material_id: Optional[str],
                              customer_id: Optional[str], net_kg: Optional[int],
                              on: Optional[date] = None) -> tuple[Optional[float], float]:
    if not material_id:
        return None, 0.0
    rate, _, _ = lookup_rate(db, tenant_id, material_id, customer_id, on)
    if rate is None:
        return None, 0.0
    if not net_kg or net_kg <= 0:
        return rate, 0.0
    mat = db.get(Material, material_id)
    tax_rate = float(mat.tax_rate) if mat else 0.0
    taxable = (net_kg / 1000.0) * rate
    return rate, round(taxable * (1.0 + tax_rate / 100.0), 2)


def customer_exposure(db: Session, tenant_id: str, customer_id: str) -> dict:
    c = db.get(Customer, customer_id)
    if not c or c.tenant_id != tenant_id:
        raise HTTPException(404, "Customer not found")
    today = date.today()
    invoiced_outstanding = float(
        db.scalar(
            select(func.coalesce(func.sum(Invoice.balance_amount), 0)).where(
                Invoice.tenant_id == tenant_id,
                Invoice.customer_id == customer_id,
                Invoice.status.in_(["issued", "partial"]),
            )
        )
        or 0
    )
    overdue_amount = float(
        db.scalar(
            select(func.coalesce(func.sum(Invoice.balance_amount), 0)).where(
                Invoice.tenant_id == tenant_id,
                Invoice.customer_id == customer_id,
                Invoice.status.in_(["issued", "partial"]),
                Invoice.due_date < today,
            )
        )
        or 0
    )
    unbilled_amount = float(
        db.scalar(
            select(func.coalesce(func.sum(Weighment.estimated_amount), 0)).where(
                Weighment.tenant_id == tenant_id,
                Weighment.customer_id == customer_id,
                Weighment.status == "completed",
                Weighment.invoice_id.is_(None),
            )
        )
        or 0
    )
    limit = float(c.credit_limit or 0)
    total_exposure = round(invoiced_outstanding + unbilled_amount, 2)
    return {
        "customer_id": c.id,
        "customer_name": c.name,
        "type": c.type,
        "credit_limit": round(limit, 2),
        "credit_days": c.credit_days,
        "invoiced_outstanding": round(invoiced_outstanding, 2),
        "unbilled_amount": round(unbilled_amount, 2),
        "total_exposure": total_exposure,
        "overdue_amount": round(overdue_amount, 2),
        "available_credit": round(max(0.0, limit - total_exposure), 2) if c.type == "credit" and limit > 0 else None,
        "over_limit": bool(c.type == "credit" and limit > 0 and total_exposure >= limit),
    }


def _verify_credit_override_user(ctx: Ctx, override) -> User:
    if override.approver_username and override.manager_pin:
        key = f"{ctx.tenant_id}:{override.approver_username}"
        recent = [t for t in _credit_pin_fails.get(key, []) if time.time() - t < 600]
        if len(recent) >= 5:
            raise HTTPException(429, "PIN locked for 10 minutes after repeated failures")
        u = ctx.db.execute(
            select(User).where(
                User.tenant_id == ctx.tenant_id,
                User.username == override.approver_username,
                User.is_active.is_(True),
            )
        ).scalar_one_or_none()
        if not u or "billing.approve" not in user_perms(ctx.db, u.id) or not verify_secret(override.manager_pin, u.pin_hash):
            _credit_pin_fails[key] = recent + [time.time()]
            audit.record(ctx, "credit_override_pin_failed", table="weighments",
                         new={"approver": override.approver_username})
            ctx.db.commit()
            raise HTTPException(403, "Manager PIN rejected for credit override")
        _credit_pin_fails.pop(key, None)
        return u
    if "billing.approve" in ctx.perms:
        return ctx.user
    raise HTTPException(403, "Manager PIN (approver_username + manager_pin) required for credit override")


def enforce_credit_limit(ctx: Ctx, customer: Optional[Customer], addition: float,
                         override) -> tuple[Optional[str], Optional[str]]:
    if not customer or customer.type != "credit":
        return None, None
    limit = float(customer.credit_limit or 0)
    if limit <= 0:
        return None, None
    exp = customer_exposure(ctx.db, ctx.tenant_id, customer.id)
    projected = round(exp["total_exposure"] + addition, 2)
    if projected <= limit:
        return None, None
    if override is None:
        raise HTTPException(
            402,
            f"Credit limit exceeded for {customer.name}: exposure ₹{exp['total_exposure']:.2f} "
            f"+ ₹{addition:.2f} = ₹{projected:.2f} exceeds limit ₹{limit:.2f} (manager override required)",
        )
    approver = _verify_credit_override_user(ctx, override)
    return approver.id, override.reason.strip()
