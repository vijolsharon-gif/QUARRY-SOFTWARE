from typing import Optional, Type

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError

from .. import audit
from ..deps import Ctx, require
from ..models import (Customer, Destination, Driver, Material, RateCard, RateCardItem,
                      Stockyard, Vehicle, utcnow)
from ..schemas import (CustomerIn, CustomerUpd, DriverIn, DriverUpd, MaterialIn, MaterialUpd,
                       NameIn, NameUpd, RateCardIn, VehicleIn, VehicleUpd, norm_vehicle)
from ..services import excel_store

router = APIRouter(tags=["masters"])


def crud(prefix: str, Model, Create: Type[BaseModel], Update: Type[BaseModel],
         search: tuple[str, ...], write=("master.write",), order="name"):
    @router.get(f"/{prefix}", name=f"list_{prefix}")
    def list_(q: Optional[str] = None, status: Optional[str] = None,
              limit: int = Query(200, le=1000), offset: int = 0,
              ctx: Ctx = Depends(require("master.read"))):
        stmt = select(Model).where(Model.tenant_id == ctx.tenant_id)
        if status and hasattr(Model, "status"):
            stmt = stmt.where(Model.status == status)
        if q:
            stmt = stmt.where(or_(*[getattr(Model, f).ilike(f"%{q}%") for f in search]))
        rows = ctx.db.execute(stmt.order_by(getattr(Model, order)).limit(limit).offset(offset)).scalars()
        return [audit.snapshot(r) for r in rows]

    @router.post(f"/{prefix}", status_code=201, name=f"create_{prefix}")
    def create_(body: Create, ctx: Ctx = Depends(require(*write))):  # type: ignore[valid-type]
        try:
            obj = audit.create(ctx, Model, **body.model_dump())
            ctx.db.commit()
        except IntegrityError:
            ctx.db.rollback()
            raise HTTPException(409, f"{prefix[:-1].title()} already exists")
        excel_store.sync_site_workbook_safe(ctx.db, ctx.tenant_id, ctx.site_id)
        return audit.snapshot(obj)

    @router.get(f"/{prefix}/{{rid}}", name=f"get_{prefix}")
    def get_(rid: str, ctx: Ctx = Depends(require("master.read"))):
        obj = ctx.db.get(Model, rid)
        if not obj or obj.tenant_id != ctx.tenant_id:
            raise HTTPException(404, "Not found")
        return audit.snapshot(obj)

    @router.patch(f"/{prefix}/{{rid}}", name=f"update_{prefix}")
    def update_(rid: str, body: Update, ctx: Ctx = Depends(require("master.write"))):  # type: ignore[valid-type]
        obj = ctx.db.get(Model, rid)
        if not obj or obj.tenant_id != ctx.tenant_id:
            raise HTTPException(404, "Not found")
        ch = body.model_dump(exclude_unset=True)
        if Model is Vehicle and "default_tare_weight" in ch:
            ch["tare_updated_at"] = utcnow()
        audit.update(ctx, obj, ch)
        ctx.db.commit()
        excel_store.sync_site_workbook_safe(ctx.db, ctx.tenant_id, ctx.site_id)
        return audit.snapshot(obj)


crud("customers", Customer, CustomerIn, CustomerUpd, ("name", "phone", "gstin"))
crud("vehicles", Vehicle, VehicleIn, VehicleUpd, ("number", "owner_name"),
     write=("master.write", "master.quick_add"), order="number")
crud("drivers", Driver, DriverIn, DriverUpd, ("name", "phone", "licence_no"),
     write=("master.write", "master.quick_add"))
crud("materials", Material, MaterialIn, MaterialUpd, ("name", "code"), order="code")
crud("destinations", Destination, NameIn, NameUpd, ("name",))
crud("stockyards", Stockyard, NameIn, NameUpd, ("name",))


@router.get("/vehicles/lookup/{number}")
def vehicle_lookup(number: str, ctx: Ctx = Depends(require("master.read"))):
    v = ctx.db.execute(select(Vehicle).where(Vehicle.tenant_id == ctx.tenant_id,
                                             Vehicle.number == norm_vehicle(number))).scalar_one_or_none()
    if not v:
        raise HTTPException(404, "Vehicle not registered")
    return audit.snapshot(v)


# ---- rates ---------------------------------------------------------------------------------
@router.post("/rate-cards", status_code=201)
def create_rate_card(body: RateCardIn, ctx: Ctx = Depends(require("master.write"))):
    card = audit.create(ctx, RateCard, name=body.name, customer_id=body.customer_id)
    for it in body.items:
        audit.create(ctx, RateCardItem, rate_card_id=card.id, **it.model_dump())
    ctx.db.commit()
    excel_store.sync_site_workbook_safe(ctx.db, ctx.tenant_id, ctx.site_id)
    return audit.snapshot(card)


@router.get("/rate-cards")
def list_rate_cards(ctx: Ctx = Depends(require("master.read"))):
    out = []
    for c in ctx.db.execute(select(RateCard).where(RateCard.tenant_id == ctx.tenant_id)).scalars():
        items = ctx.db.execute(select(RateCardItem).where(RateCardItem.rate_card_id == c.id)).scalars()
        out.append({**audit.snapshot(c), "items": [audit.snapshot(i) for i in items]})
    return out


@router.get("/rates/lookup")
def rate_lookup(material_id: str, customer_id: Optional[str] = None, on: Optional[str] = None,
                ctx: Ctx = Depends(require("master.read"))):
    from datetime import date
    d = date.fromisoformat(on) if on else date.today()
    stmt = (select(RateCardItem, RateCard).join(RateCard, RateCard.id == RateCardItem.rate_card_id)
            .where(RateCard.tenant_id == ctx.tenant_id, RateCard.status == "active",
                   RateCardItem.material_id == material_id, RateCardItem.effective_from <= d,
                   or_(RateCardItem.effective_to.is_(None), RateCardItem.effective_to >= d))
            .order_by(RateCardItem.effective_from.desc()))
    rows = ctx.db.execute(stmt).all()
    for item, card in rows:                       # customer-specific card wins
        if customer_id and card.customer_id == customer_id:
            return {"rate": float(item.rate), "card": card.name, "scope": "customer"}
    for item, card in rows:
        if card.customer_id is None:
            return {"rate": float(item.rate), "card": card.name, "scope": "default"}
    raise HTTPException(404, "No rate configured")
