"""Phase 5: Mining & Blasting, Permits, Royalty, Leases/Licences, Tally XML Export, ANPR."""
import html
from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from .. import audit
from ..deps import Ctx, require
from ..models import (BlastLog, ExcavationLog, ExplosiveStock, Invoice, LeaseLicence,
                      Material, Payment, Permit, RoyaltyRate, Tenant, Vehicle)
from ..schemas import norm_vehicle
from .weighbridge import local_today, master, names

router = APIRouter(tags=["phase5-compliance"])


class BlastIn(BaseModel):
    blast_date: Optional[date] = None
    holes_count: int = Field(gt=0)
    depth_m: float = Field(gt=0)
    explosive_type: str
    qty_kg: float = Field(gt=0)
    blaster_name: str
    licence_no: str
    remarks: Optional[str] = None


class ExplosiveTxnIn(BaseModel):
    txn_date: Optional[date] = None
    explosive_type: str
    txn_type: str = "received"   # received | issued | used | returned
    qty_kg: float = Field(gt=0)
    reference: Optional[str] = None
    remarks: Optional[str] = None


class ExcavationIn(BaseModel):
    log_date: Optional[date] = None
    overburden_m3: float = Field(default=0, ge=0)
    mineral_tonnes: float = Field(default=0, ge=0)
    bench_location: Optional[str] = None
    remarks: Optional[str] = None


class PermitIn(BaseModel):
    permit_no: str
    permit_type: str = "dispatch"
    material_id: Optional[str] = None
    valid_from: date
    valid_to: date
    quantity_allowed_tonnes: float = Field(gt=0)


class LicenceIn(BaseModel):
    licence_type: str
    licence_no: str
    issuing_authority: Optional[str] = None
    valid_from: date
    expiry_date: date
    reminder_days: int = 30


class AnprIn(BaseModel):
    hint_plate: Optional[str] = None
    camera_id: str = "front"


# ============================================================ Mining & Blasting
@router.get("/blasting")
def list_blasts(ctx: Ctx = Depends(require("compliance.read"))):
    return [audit.snapshot(r) for r in ctx.db.execute(select(BlastLog).where(
        BlastLog.tenant_id == ctx.tenant_id, BlastLog.site_id == ctx.site_id
    ).order_by(BlastLog.blast_date.desc())).scalars()]


@router.post("/blasting", status_code=201)
def create_blast(body: BlastIn, ctx: Ctx = Depends(require("compliance.write"))):
    bdate = body.blast_date or local_today(ctx)
    b = audit.create(ctx, BlastLog, blast_date=bdate, **body.model_dump(exclude={"blast_date"}))
    audit.create(ctx, ExplosiveStock, txn_date=bdate, explosive_type=body.explosive_type,
                 txn_type="used", qty_kg=body.qty_kg, reference=b.id, remarks=f"Blast by {body.blaster_name}")
    ctx.db.commit()
    return audit.snapshot(b)


@router.get("/explosives")
def list_explosives(ctx: Ctx = Depends(require("compliance.read"))):
    return [audit.snapshot(r) for r in ctx.db.execute(select(ExplosiveStock).where(
        ExplosiveStock.tenant_id == ctx.tenant_id, ExplosiveStock.site_id == ctx.site_id
    ).order_by(ExplosiveStock.txn_date.desc())).scalars()]


@router.post("/explosives", status_code=201)
def create_explosive_txn(body: ExplosiveTxnIn, ctx: Ctx = Depends(require("compliance.write"))):
    row = audit.create(ctx, ExplosiveStock, txn_date=body.txn_date or local_today(ctx),
                       **body.model_dump(exclude={"txn_date"}))
    ctx.db.commit()
    return audit.snapshot(row)


@router.get("/excavation")
def list_excavation(ctx: Ctx = Depends(require("compliance.read"))):
    return [audit.snapshot(r) for r in ctx.db.execute(select(ExcavationLog).where(
        ExcavationLog.tenant_id == ctx.tenant_id, ExcavationLog.site_id == ctx.site_id
    ).order_by(ExcavationLog.log_date.desc())).scalars()]


@router.post("/excavation", status_code=201)
def create_excavation(body: ExcavationIn, ctx: Ctx = Depends(require("compliance.write"))):
    row = audit.create(ctx, ExcavationLog, log_date=body.log_date or local_today(ctx),
                       **body.model_dump(exclude={"log_date"}))
    ctx.db.commit()
    return audit.snapshot(row)


# ============================================================ Permits & Licences
@router.get("/permits")
def list_permits(ctx: Ctx = Depends(require("compliance.read", "weighment.read"))):
    rows = ctx.db.execute(select(Permit).where(
        Permit.tenant_id == ctx.tenant_id, Permit.site_id == ctx.site_id
    ).order_by(Permit.valid_to.desc())).scalars().all()
    mn = names(ctx.db, Material, [r.material_id for r in rows])
    return [audit.snapshot(r) | {
        "material_name": mn.get(r.material_id, "All"),
        "remaining_tonnes": round(float(r.quantity_allowed_tonnes) - float(r.quantity_used_tonnes), 3),
    } for r in rows]


@router.post("/permits", status_code=201)
def create_permit(body: PermitIn, ctx: Ctx = Depends(require("compliance.write"))):
    if body.material_id:
        master(ctx, Material, body.material_id, "Material")
    try:
        p = audit.create(ctx, Permit, **body.model_dump())
        ctx.db.commit()
    except IntegrityError:
        ctx.db.rollback()
        raise HTTPException(409, "Permit number already exists")
    return audit.snapshot(p)


@router.get("/licences")
def list_licences(ctx: Ctx = Depends(require("compliance.read"))):
    today = local_today(ctx)
    rows = ctx.db.execute(select(LeaseLicence).where(
        LeaseLicence.tenant_id == ctx.tenant_id, LeaseLicence.site_id == ctx.site_id
    ).order_by(LeaseLicence.expiry_date)).scalars().all()
    return [audit.snapshot(r) | {
        "days_to_expiry": (r.expiry_date - today).days,
        "expiring_soon": (r.expiry_date - today).days <= r.reminder_days,
    } for r in rows]


@router.post("/licences", status_code=201)
def create_licence(body: LicenceIn, ctx: Ctx = Depends(require("compliance.write"))):
    row = audit.create(ctx, LeaseLicence, **body.model_dump())
    ctx.db.commit()
    return audit.snapshot(row)


# ============================================================ Tally XML Export
@router.get("/exports/tally")
def export_tally_xml(date_from: Optional[date] = None, date_to: Optional[date] = None,
                     ctx: Ctx = Depends(require("compliance.write", "billing.read", "report.view"))):
    d1 = date_from or local_today(ctx).replace(day=1)
    d2 = date_to or local_today(ctx)
    tenant = ctx.db.get(Tenant, ctx.tenant_id)
    invs = ctx.db.execute(select(Invoice).where(
        Invoice.tenant_id == ctx.tenant_id, Invoice.site_id == ctx.site_id,
        Invoice.status != "cancelled", Invoice.invoice_date >= d1, Invoice.invoice_date <= d2,
    ).order_by(Invoice.invoice_date)).scalars().all()
    pays = ctx.db.execute(select(Payment).where(
        Payment.tenant_id == ctx.tenant_id, Payment.site_id == ctx.site_id,
        Payment.status == "posted", Payment.payment_date >= d1, Payment.payment_date <= d2,
    ).order_by(Payment.payment_date)).scalars().all()

    e = html.escape
    msgs = []
    for inv in invs:
        dt = inv.invoice_date.strftime("%Y%m%d")
        msgs.append(f"""<TALLYMESSAGE xmlns:UDF="TallyUDF">
  <VOUCHER VCHTYPE="Sales" ACTION="Create">
    <DATE>{dt}</DATE>
    <VOUCHERTYPENAME>Sales</VOUCHERTYPENAME>
    <VOUCHERNUMBER>{e(inv.invoice_no)}</VOUCHERNUMBER>
    <PARTYLEDGERNAME>{e(inv.customer_name)}</PARTYLEDGERNAME>
    <NARRATION>QMS Tax Invoice {e(inv.invoice_no)}</NARRATION>
    <ALLLEDGERENTRIES.LIST>
      <LEDGERNAME>{e(inv.customer_name)}</LEDGERNAME>
      <ISDEEMEDPOSITIVE>Yes</ISDEEMEDPOSITIVE>
      <AMOUNT>-{float(inv.grand_total):.2f}</AMOUNT>
    </ALLLEDGERENTRIES.LIST>
    <ALLLEDGERENTRIES.LIST>
      <LEDGERNAME>Quarry Sales</LEDGERNAME>
      <ISDEEMEDPOSITIVE>No</ISDEEMEDPOSITIVE>
      <AMOUNT>{float(inv.subtotal):.2f}</AMOUNT>
    </ALLLEDGERENTRIES.LIST>
  </VOUCHER>
</TALLYMESSAGE>""")
    for p in pays:
        dt = p.payment_date.strftime("%Y%m%d")
        msgs.append(f"""<TALLYMESSAGE xmlns:UDF="TallyUDF">
  <VOUCHER VCHTYPE="Receipt" ACTION="Create">
    <DATE>{dt}</DATE>
    <VOUCHERTYPENAME>Receipt</VOUCHERTYPENAME>
    <VOUCHERNUMBER>{e(p.receipt_no)}</VOUCHERNUMBER>
    <NARRATION>QMS Receipt {e(p.receipt_no)} ({e(p.mode.upper())})</NARRATION>
    <ALLLEDGERENTRIES.LIST>
      <LEDGERNAME>{e(p.mode.title())} Account</LEDGERNAME>
      <ISDEEMEDPOSITIVE>Yes</ISDEEMEDPOSITIVE>
      <AMOUNT>-{float(p.amount):.2f}</AMOUNT>
    </ALLLEDGERENTRIES.LIST>
  </VOUCHER>
</TALLYMESSAGE>""")

    xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<ENVELOPE>
  <HEADER><TALLYREQUEST>Import Data</TALLYREQUEST></HEADER>
  <BODY><IMPORTDATA>
    <REQUESTDESC><REPORTNAME>Vouchers</REPORTNAME>
      <STATICVARIABLES><SVCURRENTCOMPANY>{e(tenant.name if tenant else "Quarry")}</SVCURRENTCOMPANY></STATICVARIABLES>
    </REQUESTDESC>
    <REQUESTDATA>{"".join(msgs)}</REQUESTDATA>
  </IMPORTDATA></BODY>
</ENVELOPE>"""
    return Response(xml, media_type="application/xml",
                    headers={"Content-Disposition": f'attachment; filename="tally-{d1}-{d2}.xml"'})


# ============================================================ ANPR Hook
@router.post("/anpr/recognize")
def anpr_recognize(body: AnprIn, ctx: Ctx = Depends(require("weighment.create"))):
    """Simulator/pluggable ANPR hook to auto-fill vehicle number at the weighbridge."""
    plate = norm_vehicle(body.hint_plate or "TN72AB1234")
    v = ctx.db.execute(select(Vehicle).where(
        Vehicle.tenant_id == ctx.tenant_id, Vehicle.number == plate
    )).scalar_one_or_none()
    return {
        "plate": plate,
        "camera_id": body.camera_id,
        "matched": v is not None,
        "vehicle": audit.snapshot(v) if v else None,
    }
