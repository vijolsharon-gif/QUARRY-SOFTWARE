"""Phase 2: Quotations, Delivery Challans, GST Invoices, Payments, Customer Ledger, Notifications."""
import hashlib
from datetime import date, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import HTMLResponse, Response
from sqlalchemy import select

from .. import audit
from ..config import settings
from ..deps import Ctx, require
from ..models import (Customer, DeliveryChallan, Invoice, InvoiceItem, Material,
                      NotificationLog, Payment, PaymentAllocation, Quotation,
                      QuotationItem, Tenant, Weighment, utcnow)
from ..numbering import next_number
from ..schemas import (CancelIn, ChallanCreate, EwayBillIn, InvoiceCreate, NotifyIn,
                       PaymentCreate, QuotationCreate, QuotationStatusIn)
from ..services import credit, excel_store, invoice_pdf, notifications
from .weighbridge import get_setting, local_today, names, site_of

router = APIRouter(tags=["billing"])


def _supply_type(ctx: Ctx, cust: Customer, explicit: Optional[str]) -> tuple[str, str]:
    comp_code = str(get_setting(ctx, "billing.company_state_code", "33"))
    if explicit in ("intra", "inter"):
        st = explicit
    elif cust.gstin and len(cust.gstin) >= 2:
        st = "intra" if cust.gstin[:2] == comp_code else "inter"
    else:
        st = "intra"
    if cust.gstin and len(cust.gstin) >= 2:
        pos = f"{cust.gstin[:2]}-{'Tamil Nadu' if cust.gstin[:2] == '33' else 'Outside TN'}"
    else:
        pos = f"{comp_code}-Tamil Nadu"
    return st, pos


def _calc_line(qty_tonnes: float, rate: float, tax_rate: float, supply_type: str) -> dict:
    taxable = round(qty_tonnes * rate, 2)
    if supply_type == "inter":
        cgst_r = sgst_r = cgst_a = sgst_a = 0.0
        igst_r = round(tax_rate, 2)
        igst_a = round(taxable * igst_r / 100.0, 2)
    else:
        cgst_r = sgst_r = round(tax_rate / 2.0, 2)
        cgst_a = round(taxable * cgst_r / 100.0, 2)
        sgst_a = round(taxable * sgst_r / 100.0, 2)
        igst_r = igst_a = 0.0
    total = round(taxable + cgst_a + sgst_a + igst_a, 2)
    return {
        "taxable_amount": taxable,
        "cgst_rate": cgst_r, "cgst_amount": cgst_a,
        "sgst_rate": sgst_r, "sgst_amount": sgst_a,
        "igst_rate": igst_r, "igst_amount": igst_a,
        "line_total": total,
    }


def _must_customer(ctx: Ctx, cid: str) -> Customer:
    c = ctx.db.get(Customer, cid)
    if not c or c.tenant_id != ctx.tenant_id:
        raise HTTPException(422, "Unknown customer")
    return c


def _must_material(ctx: Ctx, mid: str) -> Material:
    m = ctx.db.get(Material, mid)
    if not m or m.tenant_id != ctx.tenant_id:
        raise HTTPException(422, "Unknown material")
    return m


# ================================================================== Quotations
@router.get("/quotations")
def list_quotations(customer_id: Optional[str] = None, status: Optional[str] = None,
                    limit: int = Query(100, le=500), ctx: Ctx = Depends(require("billing.read"))):
    stmt = select(Quotation).where(Quotation.tenant_id == ctx.tenant_id, Quotation.site_id == ctx.site_id)
    if customer_id:
        stmt = stmt.where(Quotation.customer_id == customer_id)
    if status:
        stmt = stmt.where(Quotation.status == status)
    rows = ctx.db.execute(stmt.order_by(Quotation.quote_date.desc(), Quotation.quote_seq.desc()).limit(limit)).scalars().all()
    cn = names(ctx.db, Customer, [r.customer_id for r in rows])
    return [audit.snapshot(r) | {"customer_name": cn.get(r.customer_id, "")} for r in rows]


@router.post("/quotations", status_code=201)
def create_quotation(body: QuotationCreate, ctx: Ctx = Depends(require("billing.write"))):
    cust = _must_customer(ctx, body.customer_id)
    qdate = body.quote_date or local_today(ctx)
    st, _ = _supply_type(ctx, cust, body.supply_type)
    prefix = get_setting(ctx, "quote.prefix", f"QT-{site_of(ctx).code}-")
    qno, qseq = next_number(ctx.db, ctx.tenant_id, ctx.site_id, "quotation", prefix, qdate)
    q = audit.create(
        ctx, Quotation, quote_no=qno, quote_seq=qseq, quote_date=qdate,
        valid_until=body.valid_until or (qdate + timedelta(days=15)),
        customer_id=cust.id, supply_type=st, status="draft", remarks=body.remarks,
    )
    sub = tax_sum = 0.0
    for it in body.items:
        mat = _must_material(ctx, it.material_id)
        rate = it.rate
        if rate is None:
            rate, _, _ = credit.lookup_rate(ctx.db, ctx.tenant_id, mat.id, cust.id, qdate)
        if rate is None:
            raise HTTPException(422, f"No rate configured for material {mat.code}")
        calc = _calc_line(it.qty_tonnes, rate, float(mat.tax_rate), st)
        tax_amt = round(calc["cgst_amount"] + calc["sgst_amount"] + calc["igst_amount"], 2)
        audit.create(
            ctx, QuotationItem, quotation_id=q.id, material_id=mat.id, material_name=mat.name,
            hsn_code=mat.hsn_code, qty_tonnes=it.qty_tonnes, rate=rate, tax_rate=float(mat.tax_rate),
            taxable_amount=calc["taxable_amount"], tax_amount=tax_amt, line_total=calc["line_total"],
        )
        sub += calc["taxable_amount"]
        tax_sum += tax_amt
    q.subtotal = round(sub, 2)
    q.tax_total = round(tax_sum, 2)
    q.grand_total = round(sub + tax_sum, 2)
    ctx.db.commit()
    excel_store.sync_site_workbook_safe(ctx.db, ctx.tenant_id, ctx.site_id)
    return get_quotation(q.id, ctx)


@router.get("/quotations/{qid}")
def get_quotation(qid: str, ctx: Ctx = Depends(require("billing.read"))):
    q = ctx.db.get(Quotation, qid)
    if not q or q.tenant_id != ctx.tenant_id or q.site_id != ctx.site_id:
        raise HTTPException(404, "Quotation not found")
    cust = ctx.db.get(Customer, q.customer_id)
    items = ctx.db.execute(select(QuotationItem).where(QuotationItem.quotation_id == q.id)).scalars().all()
    return audit.snapshot(q) | {
        "customer_name": cust.name if cust else "",
        "items": [audit.snapshot(i) for i in items],
    }


@router.post("/quotations/{qid}/status")
def update_quotation_status(qid: str, body: QuotationStatusIn, ctx: Ctx = Depends(require("billing.write"))):
    q = ctx.db.get(Quotation, qid)
    if not q or q.tenant_id != ctx.tenant_id or q.site_id != ctx.site_id:
        raise HTTPException(404, "Quotation not found")
    if q.status == "cancelled":
        raise HTTPException(409, "Quotation is cancelled")
    ch = {"status": body.status}
    if body.status == "cancelled":
        if not (body.reason or "").strip():
            raise HTTPException(422, "Cancel reason is required")
        ch.update(cancel_reason=body.reason, cancelled_by=ctx.user.id, cancelled_at=utcnow())
    audit.update(ctx, q, ch, action="quotation_status")
    ctx.db.commit()
    excel_store.sync_site_workbook_safe(ctx.db, ctx.tenant_id, ctx.site_id)
    return audit.snapshot(q)


# ============================================================ Delivery Challans
@router.get("/challans")
def list_challans(customer_id: Optional[str] = None, status: Optional[str] = None,
                  limit: int = Query(100, le=500), ctx: Ctx = Depends(require("billing.read"))):
    stmt = select(DeliveryChallan).where(DeliveryChallan.tenant_id == ctx.tenant_id,
                                         DeliveryChallan.site_id == ctx.site_id)
    if customer_id:
        stmt = stmt.where(DeliveryChallan.customer_id == customer_id)
    if status:
        stmt = stmt.where(DeliveryChallan.status == status)
    rows = ctx.db.execute(stmt.order_by(DeliveryChallan.challan_date.desc(),
                                        DeliveryChallan.challan_seq.desc()).limit(limit)).scalars().all()
    cn = names(ctx.db, Customer, [r.customer_id for r in rows])
    mn = names(ctx.db, Material, [r.material_id for r in rows])
    return [audit.snapshot(r) | {"customer_name": cn.get(r.customer_id, ""), "material_name": mn.get(r.material_id, "")}
            for r in rows]


@router.post("/challans", status_code=201)
def create_challan(body: ChallanCreate, ctx: Ctx = Depends(require("billing.write"))):
    cust = _must_customer(ctx, body.customer_id)
    cdate = body.challan_date or local_today(ctx)
    mat_id = body.material_id
    qty = body.qty_tonnes
    veh_no = body.vehicle_no
    drv_name = body.driver_name
    dst_name = body.destination_name
    if body.weighment_id:
        w = ctx.db.get(Weighment, body.weighment_id)
        if not w or w.tenant_id != ctx.tenant_id or w.site_id != ctx.site_id:
            raise HTTPException(422, "Unknown weighment")
        if w.status != "completed" or not w.net_weight:
            raise HTTPException(422, "Only completed weighments can generate a delivery challan")
        if w.customer_id and w.customer_id != cust.id:
            raise HTTPException(422, "Weighment belongs to a different customer")
        mat_id = mat_id or w.material_id
        qty = qty or round(w.net_weight / 1000.0, 3)
        veh_no = veh_no or w.vehicle_no
    if not mat_id or not qty:
        raise HTTPException(422, "material_id and qty_tonnes (or a completed weighment_id) are required")
    mat = _must_material(ctx, mat_id)
    rate = body.rate
    if rate is None:
        r_lookup, _, _ = credit.lookup_rate(ctx.db, ctx.tenant_id, mat.id, cust.id, cdate)
        rate = r_lookup or 0.0
    prefix = get_setting(ctx, "challan.prefix", f"DC-{site_of(ctx).code}-")
    cno, cseq = next_number(ctx.db, ctx.tenant_id, ctx.site_id, "challan", prefix, cdate)
    ch = audit.create(
        ctx, DeliveryChallan, challan_no=cno, challan_seq=cseq, challan_date=cdate,
        customer_id=cust.id, weighment_id=body.weighment_id, material_id=mat.id,
        vehicle_no=veh_no, driver_name=drv_name, destination_name=dst_name,
        qty_tonnes=qty, rate=rate, amount=round(qty * rate, 2), status="issued", remarks=body.remarks,
    )
    ctx.db.commit()
    excel_store.sync_site_workbook_safe(ctx.db, ctx.tenant_id, ctx.site_id)
    return audit.snapshot(ch) | {"customer_name": cust.name, "material_name": mat.name}


@router.post("/challans/{cid}/cancel")
def cancel_challan(cid: str, body: CancelIn, ctx: Ctx = Depends(require("billing.approve"))):
    ch = ctx.db.get(DeliveryChallan, cid)
    if not ch or ch.tenant_id != ctx.tenant_id or ch.site_id != ctx.site_id:
        raise HTTPException(404, "Challan not found")
    if ch.status == "cancelled":
        raise HTTPException(409, "Challan already cancelled")
    if ch.status == "invoiced":
        raise HTTPException(409, "Cancel the linked invoice before cancelling this challan")
    audit.update(ctx, ch, {
        "status": "cancelled", "cancel_reason": body.reason,
        "cancelled_by": ctx.user.id, "cancelled_at": utcnow(),
    }, action="challan_cancel")
    ctx.db.commit()
    excel_store.sync_site_workbook_safe(ctx.db, ctx.tenant_id, ctx.site_id)
    return audit.snapshot(ch)


# ================================================================== Invoices
@router.get("/invoices")
def list_invoices(customer_id: Optional[str] = None, status: Optional[str] = None,
                  date_from: Optional[date] = None, date_to: Optional[date] = None,
                  q: Optional[str] = None, limit: int = Query(100, le=500),
                  ctx: Ctx = Depends(require("billing.read"))):
    stmt = select(Invoice).where(Invoice.tenant_id == ctx.tenant_id, Invoice.site_id == ctx.site_id)
    if customer_id:
        stmt = stmt.where(Invoice.customer_id == customer_id)
    if status:
        stmt = stmt.where(Invoice.status == status)
    if date_from:
        stmt = stmt.where(Invoice.invoice_date >= date_from)
    if date_to:
        stmt = stmt.where(Invoice.invoice_date <= date_to)
    if q:
        stmt = stmt.where(Invoice.invoice_no.ilike(f"%{q}%"))
    rows = ctx.db.execute(stmt.order_by(Invoice.invoice_date.desc(), Invoice.invoice_seq.desc()).limit(limit)).scalars().all()
    return [audit.snapshot(r) for r in rows]


@router.post("/invoices", status_code=201)
def create_invoice(body: InvoiceCreate, ctx: Ctx = Depends(require("billing.write"))):
    if not body.weighment_ids and not body.challan_ids and not body.items:
        raise HTTPException(422, "Provide weighment_ids, challan_ids, or manual items")
    cust = _must_customer(ctx, body.customer_id)
    idate = body.invoice_date or local_today(ctx)
    due = body.due_date or (idate + timedelta(days=cust.credit_days or 0))
    st, pos = _supply_type(ctx, cust, body.supply_type)
    if body.place_of_supply:
        pos = body.place_of_supply

    lines = []
    linked_weighments: list[Weighment] = []
    linked_challans: list[DeliveryChallan] = []

    for wid in body.weighment_ids:
        w = ctx.db.get(Weighment, wid)
        if not w or w.tenant_id != ctx.tenant_id or w.site_id != ctx.site_id:
            raise HTTPException(422, f"Unknown weighment {wid}")
        if w.status != "completed" or not w.net_weight or w.net_weight <= 0:
            raise HTTPException(422, f"Ticket {w.ticket_no} is not completed with positive net weight")
        if w.invoice_id:
            raise HTTPException(409, f"Ticket {w.ticket_no} is already invoiced")
        if w.customer_id and w.customer_id != cust.id:
            raise HTTPException(422, f"Ticket {w.ticket_no} belongs to another customer")
        if not w.material_id:
            raise HTTPException(422, f"Ticket {w.ticket_no} has no material assigned")
        mat = _must_material(ctx, w.material_id)
        qty = round(w.net_weight / 1000.0, 3)
        rate = body.rate_overrides.get(wid) or body.rate_overrides.get(mat.id)
        if rate is None:
            rate = float(w.unit_rate) if w.unit_rate else credit.lookup_rate(ctx.db, ctx.tenant_id, mat.id, cust.id, idate)[0]
        if not rate or rate <= 0:
            raise HTTPException(422, f"No rate configured for {mat.code} (ticket {w.ticket_no})")
        lines.append((mat, qty, float(rate), float(mat.tax_rate), w.id, None))
        linked_weighments.append(w)

    for cid in body.challan_ids:
        ch = ctx.db.get(DeliveryChallan, cid)
        if not ch or ch.tenant_id != ctx.tenant_id or ch.site_id != ctx.site_id:
            raise HTTPException(422, f"Unknown challan {cid}")
        if ch.status != "issued":
            raise HTTPException(409, f"Challan {ch.challan_no} is {ch.status}")
        if ch.customer_id != cust.id:
            raise HTTPException(422, f"Challan {ch.challan_no} belongs to another customer")
        if ch.weighment_id:
            w = ctx.db.get(Weighment, ch.weighment_id)
            if w and w.invoice_id:
                raise HTTPException(409, f"Ticket linked to {ch.challan_no} is already invoiced")
            if w and w not in linked_weighments:
                linked_weighments.append(w)
        mat = _must_material(ctx, ch.material_id)
        rate = body.rate_overrides.get(cid) or body.rate_overrides.get(mat.id) or float(ch.rate or 0)
        if rate <= 0:
            rate = credit.lookup_rate(ctx.db, ctx.tenant_id, mat.id, cust.id, idate)[0] or 0
        if rate <= 0:
            raise HTTPException(422, f"No rate configured for challan {ch.challan_no}")
        lines.append((mat, float(ch.qty_tonnes), float(rate), float(mat.tax_rate), ch.weighment_id, ch.id))
        linked_challans.append(ch)

    for it in body.items:
        mat = _must_material(ctx, it.material_id)
        rate = it.rate or body.rate_overrides.get(mat.id) or credit.lookup_rate(ctx.db, ctx.tenant_id, mat.id, cust.id, idate)[0]
        if not rate or rate <= 0:
            raise HTTPException(422, f"No rate configured for {mat.code}")
        tr = it.tax_rate if it.tax_rate is not None else float(mat.tax_rate)
        lines.append((mat, it.qty_tonnes, float(rate), float(tr), None, None))

    prefix = get_setting(ctx, "invoice.prefix", f"INV-{site_of(ctx).code}-")
    ino, iseq = next_number(ctx.db, ctx.tenant_id, ctx.site_id, "invoice", prefix, idate)
    inv = audit.create(
        ctx, Invoice, invoice_no=ino, invoice_seq=iseq, invoice_date=idate, due_date=due,
        customer_id=cust.id, customer_name=cust.name, customer_gstin=cust.gstin,
        place_of_supply=pos, supply_type=st, status="issued", remarks=body.remarks,
    )

    sub = cgst_t = sgst_t = igst_t = 0.0
    for mat, qty, rate, tr, wid, cid in lines:
        calc = _calc_line(qty, rate, tr, st)
        audit.create(
            ctx, InvoiceItem, invoice_id=inv.id, weighment_id=wid, challan_id=cid,
            material_id=mat.id, material_name=mat.name, hsn_code=mat.hsn_code,
            qty_tonnes=qty, rate=rate, tax_rate=tr, **calc,
        )
        sub += calc["taxable_amount"]
        cgst_t += calc["cgst_amount"]
        sgst_t += calc["sgst_amount"]
        igst_t += calc["igst_amount"]

    raw_total = sub + cgst_t + sgst_t + igst_t
    do_round = get_setting(ctx, "billing.round_off", True)
    grand = round(raw_total, 0) if do_round else round(raw_total, 2)
    inv.subtotal = round(sub, 2)
    inv.cgst_total = round(cgst_t, 2)
    inv.sgst_total = round(sgst_t, 2)
    inv.igst_total = round(igst_t, 2)
    inv.round_off = round(grand - raw_total, 2)
    inv.grand_total = grand
    inv.paid_amount = 0.0
    inv.balance_amount = grand

    for w in linked_weighments:
        audit.update(ctx, w, {"invoice_id": inv.id}, action="weighment_invoiced")
    for ch in linked_challans:
        audit.update(ctx, ch, {"status": "invoiced", "invoice_id": inv.id}, action="challan_invoiced")

    ctx.db.commit()
    excel_store.sync_site_workbook_safe(ctx.db, ctx.tenant_id, ctx.site_id)
    return get_invoice(inv.id, ctx)


@router.get("/invoices/{iid}")
def get_invoice(iid: str, ctx: Ctx = Depends(require("billing.read"))):
    inv = ctx.db.get(Invoice, iid)
    if not inv or inv.tenant_id != ctx.tenant_id or inv.site_id != ctx.site_id:
        raise HTTPException(404, "Invoice not found")
    items = ctx.db.execute(select(InvoiceItem).where(InvoiceItem.invoice_id == inv.id)).scalars().all()
    allocs = ctx.db.execute(
        select(PaymentAllocation, Payment.receipt_no, Payment.payment_date, Payment.mode)
        .join(Payment, Payment.id == PaymentAllocation.payment_id)
        .where(PaymentAllocation.invoice_id == inv.id, PaymentAllocation.status == "active")
    ).all()
    return audit.snapshot(inv) | {
        "items": [audit.snapshot(i) for i in items],
        "allocations": [
            audit.snapshot(a) | {"receipt_no": rno, "payment_date": pdate.isoformat(), "mode": mode}
            for a, rno, pdate, mode in allocs
        ],
    }


@router.get("/invoices/{iid}/print")
def print_invoice(iid: str, format: str = Query("html", pattern="^(html|pdf)$"),
                  ctx: Ctx = Depends(require("billing.read"))):
    inv = get_invoice(iid, ctx)
    tenant = ctx.db.get(Tenant, ctx.tenant_id)
    site = site_of(ctx)
    gstin = get_setting(ctx, "billing.company_gstin", "UNREGISTERED")
    addr = get_setting(ctx, "billing.company_address", site.address or site.state)
    if format == "pdf":
        pdf = invoice_pdf.render_invoice_pdf(inv, tenant.name, gstin, addr, site.name)
        return Response(pdf, media_type="application/pdf",
                        headers={"Content-Disposition": f'attachment; filename="{inv["invoice_no"].replace("/", "-")}.pdf"'})
    return HTMLResponse(invoice_pdf.render_invoice_html(inv, tenant.name, gstin, addr, site.name))


@router.post("/invoices/{iid}/eway-bill")
def set_eway_bill(iid: str, body: EwayBillIn, ctx: Ctx = Depends(require("billing.write"))):
    inv = ctx.db.get(Invoice, iid)
    if not inv or inv.tenant_id != ctx.tenant_id or inv.site_id != ctx.site_id:
        raise HTTPException(404, "Invoice not found")
    if inv.status == "cancelled":
        raise HTTPException(409, "Cannot attach e-Way Bill to a cancelled invoice")
    audit.update(ctx, inv, {
        "eway_bill_no": body.eway_bill_no.strip(),
        "eway_bill_valid_until": utcnow() + timedelta(hours=body.valid_hours),
    }, action="eway_bill_updated")
    ctx.db.commit()
    excel_store.sync_site_workbook_safe(ctx.db, ctx.tenant_id, ctx.site_id)
    return audit.snapshot(inv)


@router.post("/invoices/{iid}/einvoice")
def generate_einvoice(iid: str, ctx: Ctx = Depends(require("billing.write"))):
    inv = ctx.db.get(Invoice, iid)
    if not inv or inv.tenant_id != ctx.tenant_id or inv.site_id != ctx.site_id:
        raise HTTPException(404, "Invoice not found")
    if inv.status == "cancelled":
        raise HTTPException(409, "Cannot generate e-Invoice for a cancelled invoice")
    if inv.einvoice_status == "generated" and inv.irn:
        return audit.snapshot(inv)
    seller_gstin = get_setting(ctx, "billing.company_gstin", "33AAACD1234E1Z5")
    if settings.einvoice_provider == "nic_api":
        raise HTTPException(501, "Live NIC GSP credentials not configured; use simulator or configure GSP")
    irn = hashlib.sha256(f"{seller_gstin}|{inv.invoice_no}|{inv.invoice_date}|{inv.grand_total}".encode()).hexdigest()
    ack_no = str(112000000000 + inv.invoice_seq)
    ack_dt = utcnow()
    qr_payload = (f"GSTIN:{seller_gstin}|Buyer:{inv.customer_gstin or 'URP'}|"
                  f"DocNo:{inv.invoice_no}|DocDt:{inv.invoice_date}|Tot:{inv.grand_total:.2f}|IRN:{irn}")
    audit.update(ctx, inv, {
        "irn": irn, "ack_no": ack_no, "ack_date": ack_dt,
        "einvoice_qr": qr_payload, "einvoice_status": "generated",
    }, action="einvoice_generated")
    ctx.db.commit()
    excel_store.sync_site_workbook_safe(ctx.db, ctx.tenant_id, ctx.site_id)
    return audit.snapshot(inv)


@router.post("/invoices/{iid}/cancel")
def cancel_invoice(iid: str, body: CancelIn, ctx: Ctx = Depends(require("billing.approve"))):
    inv = ctx.db.get(Invoice, iid)
    if not inv or inv.tenant_id != ctx.tenant_id or inv.site_id != ctx.site_id:
        raise HTTPException(404, "Invoice not found")
    if inv.status == "cancelled":
        raise HTTPException(409, "Invoice already cancelled")

    # Release linked weighments and challans so they can be re-billed cleanly
    for w in ctx.db.execute(select(Weighment).where(Weighment.invoice_id == inv.id)).scalars():
        audit.update(ctx, w, {"invoice_id": None}, action="weighment_unbilled")
    for ch in ctx.db.execute(select(DeliveryChallan).where(DeliveryChallan.invoice_id == inv.id)).scalars():
        audit.update(ctx, ch, {"invoice_id": None, "status": "issued"}, action="challan_unbilled")

    # Reverse any active payment allocations back onto payments' unallocated balance
    allocs = ctx.db.execute(
        select(PaymentAllocation).where(PaymentAllocation.invoice_id == inv.id, PaymentAllocation.status == "active")
    ).scalars().all()
    for a in allocs:
        pay = ctx.db.get(Payment, a.payment_id)
        amt = float(a.amount)
        audit.update(ctx, a, {"status": "reversed"}, action="allocation_reversed")
        if pay and pay.status != "cancelled":
            audit.update(ctx, pay, {
                "allocated_amount": round(max(0.0, float(pay.allocated_amount) - amt), 2),
                "unallocated_amount": round(float(pay.unallocated_amount) + amt, 2),
            }, action="payment_unallocated")

    audit.update(ctx, inv, {
        "status": "cancelled", "paid_amount": 0.0, "balance_amount": 0.0,
        "cancel_reason": body.reason, "cancelled_by": ctx.user.id, "cancelled_at": utcnow(),
    }, action="invoice_cancel")
    ctx.db.commit()
    excel_store.sync_site_workbook_safe(ctx.db, ctx.tenant_id, ctx.site_id)
    return audit.snapshot(inv)


# ================================================================== Payments
@router.get("/payments")
def list_payments(customer_id: Optional[str] = None, mode: Optional[str] = None,
                  status: Optional[str] = None, date_from: Optional[date] = None,
                  date_to: Optional[date] = None, limit: int = Query(100, le=500),
                  ctx: Ctx = Depends(require("billing.read"))):
    stmt = select(Payment).where(Payment.tenant_id == ctx.tenant_id, Payment.site_id == ctx.site_id)
    if customer_id:
        stmt = stmt.where(Payment.customer_id == customer_id)
    if mode:
        stmt = stmt.where(Payment.mode == mode)
    if status:
        stmt = stmt.where(Payment.status == status)
    if date_from:
        stmt = stmt.where(Payment.payment_date >= date_from)
    if date_to:
        stmt = stmt.where(Payment.payment_date <= date_to)
    rows = ctx.db.execute(stmt.order_by(Payment.payment_date.desc(), Payment.receipt_seq.desc()).limit(limit)).scalars().all()
    cn = names(ctx.db, Customer, [r.customer_id for r in rows])
    return [audit.snapshot(r) | {"customer_name": cn.get(r.customer_id, "")} for r in rows]


@router.post("/payments", status_code=201)
def create_payment(body: PaymentCreate, ctx: Ctx = Depends(require("billing.write"))):
    cust = _must_customer(ctx, body.customer_id)
    pdate = body.payment_date or local_today(ctx)
    amt = round(body.amount, 2)
    prefix = get_setting(ctx, "receipt.prefix", f"RCP-{site_of(ctx).code}-")
    rno, rseq = next_number(ctx.db, ctx.tenant_id, ctx.site_id, "receipt", prefix, pdate)
    pay = audit.create(
        ctx, Payment, receipt_no=rno, receipt_seq=rseq, payment_date=pdate,
        customer_id=cust.id, amount=amt, allocated_amount=0.0, unallocated_amount=amt,
        mode=body.mode, reference=body.reference, remarks=body.remarks, status="posted",
    )

    if body.allocations:
        tot_req = round(sum(a.amount for a in body.allocations), 2)
        if tot_req > amt:
            raise HTTPException(422, f"Total allocation ₹{tot_req:.2f} exceeds payment amount ₹{amt:.2f}")
        for alloc in body.allocations:
            inv = ctx.db.get(Invoice, alloc.invoice_id)
            if not inv or inv.tenant_id != ctx.tenant_id or inv.site_id != ctx.site_id:
                raise HTTPException(422, f"Unknown invoice {alloc.invoice_id}")
            if inv.customer_id != cust.id:
                raise HTTPException(422, f"Invoice {inv.invoice_no} belongs to another customer")
            if inv.status in ("cancelled", "paid"):
                raise HTTPException(409, f"Invoice {inv.invoice_no} is {inv.status}")
            take = round(alloc.amount, 2)
            if take > float(inv.balance_amount):
                raise HTTPException(422, f"Allocation ₹{take:.2f} exceeds invoice {inv.invoice_no} balance ₹{float(inv.balance_amount):.2f}")
            audit.create(ctx, PaymentAllocation, payment_id=pay.id, invoice_id=inv.id, amount=take, status="active")
            new_paid = round(float(inv.paid_amount) + take, 2)
            new_bal = round(float(inv.grand_total) - new_paid, 2)
            audit.update(ctx, inv, {
                "paid_amount": new_paid,
                "balance_amount": max(0.0, new_bal),
                "status": "paid" if new_bal <= 0 else "partial",
            }, action="invoice_payment")
        audit.update(ctx, pay, {
            "allocated_amount": tot_req,
            "unallocated_amount": round(amt - tot_req, 2),
        }, action="payment_allocated")
    elif body.auto_allocate:
        excel_store._auto_allocate_fifo(ctx, pay)

    ctx.db.commit()
    excel_store.sync_site_workbook_safe(ctx.db, ctx.tenant_id, ctx.site_id)
    return get_payment(pay.id, ctx)


@router.get("/payments/{pid}")
def get_payment(pid: str, ctx: Ctx = Depends(require("billing.read"))):
    pay = ctx.db.get(Payment, pid)
    if not pay or pay.tenant_id != ctx.tenant_id or pay.site_id != ctx.site_id:
        raise HTTPException(404, "Payment not found")
    cust = ctx.db.get(Customer, pay.customer_id)
    allocs = ctx.db.execute(
        select(PaymentAllocation, Invoice.invoice_no)
        .join(Invoice, Invoice.id == PaymentAllocation.invoice_id)
        .where(PaymentAllocation.payment_id == pay.id)
    ).all()
    return audit.snapshot(pay) | {
        "customer_name": cust.name if cust else "",
        "allocations": [audit.snapshot(a) | {"invoice_no": ino} for a, ino in allocs],
    }


@router.get("/payments/{pid}/print")
def print_receipt(pid: str, ctx: Ctx = Depends(require("billing.read"))):
    pay = get_payment(pid, ctx)
    tenant = ctx.db.get(Tenant, ctx.tenant_id)
    site = site_of(ctx)
    return HTMLResponse(invoice_pdf.render_receipt_html(pay, pay["customer_name"], tenant.name, site.name))


@router.post("/payments/{pid}/cancel")
def cancel_payment(pid: str, body: CancelIn, ctx: Ctx = Depends(require("billing.approve"))):
    pay = ctx.db.get(Payment, pid)
    if not pay or pay.tenant_id != ctx.tenant_id or pay.site_id != ctx.site_id:
        raise HTTPException(404, "Payment not found")
    if pay.status == "cancelled":
        raise HTTPException(409, "Payment already cancelled")

    allocs = ctx.db.execute(
        select(PaymentAllocation).where(PaymentAllocation.payment_id == pay.id, PaymentAllocation.status == "active")
    ).scalars().all()
    for a in allocs:
        inv = ctx.db.get(Invoice, a.invoice_id)
        amt = float(a.amount)
        audit.update(ctx, a, {"status": "reversed"}, action="allocation_reversed")
        if inv and inv.status != "cancelled":
            new_paid = round(max(0.0, float(inv.paid_amount) - amt), 2)
            new_bal = round(float(inv.grand_total) - new_paid, 2)
            audit.update(ctx, inv, {
                "paid_amount": new_paid,
                "balance_amount": new_bal,
                "status": "issued" if new_paid <= 0 else "partial",
            }, action="invoice_payment_reversed")

    audit.update(ctx, pay, {
        "status": "cancelled", "allocated_amount": 0.0, "unallocated_amount": 0.0,
        "cancel_reason": body.reason, "cancelled_by": ctx.user.id, "cancelled_at": utcnow(),
    }, action="payment_cancel")
    ctx.db.commit()
    excel_store.sync_site_workbook_safe(ctx.db, ctx.tenant_id, ctx.site_id)
    return audit.snapshot(pay)


# =================================================== Credit & Customer Ledger
@router.get("/customers/{cid}/credit")
def customer_credit(cid: str, ctx: Ctx = Depends(require("master.read"))):
    return credit.customer_exposure(ctx.db, ctx.tenant_id, cid)


@router.get("/customers/{cid}/ledger")
def customer_ledger(cid: str, date_from: Optional[date] = None, date_to: Optional[date] = None,
                    ctx: Ctx = Depends(require("billing.read"))):
    cust = _must_customer(ctx, cid)
    invs = ctx.db.execute(
        select(Invoice).where(
            Invoice.tenant_id == ctx.tenant_id, Invoice.customer_id == cid, Invoice.status != "cancelled"
        ).order_by(Invoice.invoice_date, Invoice.invoice_seq)
    ).scalars().all()
    pays = ctx.db.execute(
        select(Payment).where(
            Payment.tenant_id == ctx.tenant_id, Payment.customer_id == cid, Payment.status != "cancelled"
        ).order_by(Payment.payment_date, Payment.receipt_seq)
    ).scalars().all()

    events = []
    for i in invs:
        events.append({
            "date": i.invoice_date, "sort_ts": i.created_at, "type": "invoice",
            "ref_no": i.invoice_no, "id": i.id, "description": f"Tax Invoice ({i.status})",
            "debit": float(i.grand_total), "credit": 0.0,
        })
    for p in pays:
        events.append({
            "date": p.payment_date, "sort_ts": p.created_at, "type": "payment",
            "ref_no": p.receipt_no, "id": p.id, "description": f"Payment ({p.mode.upper()}{': ' + p.reference if p.reference else ''})",
            "debit": 0.0, "credit": float(p.amount),
        })
    events.sort(key=lambda e: (e["date"], e["sort_ts"]))

    opening = 0.0
    running = 0.0
    entries = []
    for ev in events:
        if date_from and ev["date"] < date_from:
            opening = round(opening + ev["debit"] - ev["credit"], 2)
            running = opening
            continue
        if date_to and ev["date"] > date_to:
            continue
        running = round(running + ev["debit"] - ev["credit"], 2)
        entries.append({
            "date": ev["date"].isoformat(), "type": ev["type"], "ref_no": ev["ref_no"],
            "id": ev["id"], "description": ev["description"],
            "debit": ev["debit"], "credit": ev["credit"], "balance": running,
        })

    exp = credit.customer_exposure(ctx.db, ctx.tenant_id, cid)
    unbilled = ctx.db.execute(
        select(Weighment).where(
            Weighment.tenant_id == ctx.tenant_id, Weighment.customer_id == cid,
            Weighment.status == "completed", Weighment.invoice_id.is_(None),
        ).order_by(Weighment.completed_at.desc())
    ).scalars().all()
    return {
        "customer": audit.snapshot(cust),
        "exposure": exp,
        "opening_balance": opening,
        "closing_balance": running,
        "entries": entries,
        "unbilled_tickets": [
            {"id": w.id, "ticket_no": w.ticket_no, "vehicle_no": w.vehicle_no,
             "net_kg": w.net_weight, "estimated_amount": float(w.estimated_amount or 0),
             "completed_at": w.completed_at.isoformat() if w.completed_at else None}
            for w in unbilled
        ],
    }


# ============================================================ Notifications
@router.get("/notifications")
def list_notifications(limit: int = Query(50, le=200), ctx: Ctx = Depends(require("notify.send"))):
    rows = ctx.db.execute(
        select(NotificationLog).where(NotificationLog.tenant_id == ctx.tenant_id)
        .order_by(NotificationLog.created_at.desc()).limit(limit)
    ).scalars().all()
    return [audit.snapshot(r) for r in rows]


@router.post("/notifications/send", status_code=201)
def send_notification_api(body: NotifyIn, ctx: Ctx = Depends(require("notify.send"))):
    recipient = body.recipient
    msg = body.custom_message
    tenant = ctx.db.get(Tenant, ctx.tenant_id)
    brand = tenant.name if tenant else "Quarry"

    if body.entity_type == "ticket":
        w = ctx.db.get(Weighment, body.entity_id)
        if not w or w.tenant_id != ctx.tenant_id:
            raise HTTPException(404, "Ticket not found")
        cust = ctx.db.get(Customer, w.customer_id) if w.customer_id else None
        mat = ctx.db.get(Material, w.material_id) if w.material_id else None
        recipient = recipient or (cust.phone if cust else None)
        if not msg:
            net_t = (w.net_weight or 0) / 1000.0
            msg = f"{brand}: Ticket {w.ticket_no} | {w.vehicle_no} | {mat.name if mat else '-'} | Net {net_t:.3f} t"
    elif body.entity_type == "invoice":
        inv = ctx.db.get(Invoice, body.entity_id)
        if not inv or inv.tenant_id != ctx.tenant_id:
            raise HTTPException(404, "Invoice not found")
        cust = ctx.db.get(Customer, inv.customer_id)
        recipient = recipient or (cust.phone if cust else None)
        if not msg:
            msg = (f"{brand}: Tax Invoice {inv.invoice_no} dated {inv.invoice_date} for ₹{float(inv.grand_total):.2f}. "
                   f"Balance due ₹{float(inv.balance_amount):.2f} by {inv.due_date}.")
    elif body.entity_type == "payment":
        pay = ctx.db.get(Payment, body.entity_id)
        if not pay or pay.tenant_id != ctx.tenant_id:
            raise HTTPException(404, "Payment not found")
        cust = ctx.db.get(Customer, pay.customer_id)
        recipient = recipient or (cust.phone if cust else None)
        if not msg:
            msg = f"{brand}: Payment Receipt {pay.receipt_no} for ₹{float(pay.amount):.2f} ({pay.mode.upper()}) received. Thank you!"
    elif body.entity_type == "reminder":
        cust = _must_customer(ctx, body.entity_id)
        recipient = recipient or cust.phone
        exp = credit.customer_exposure(ctx.db, ctx.tenant_id, cust.id)
        if not msg:
            msg = (f"{brand}: Payment reminder for {cust.name}. Outstanding balance: "
                   f"₹{exp['invoiced_outstanding']:.2f} (Overdue: ₹{exp['overdue_amount']:.2f}).")

    if not recipient:
        raise HTTPException(422, "Recipient phone number is required (customer has no phone on file)")
    log = notifications.send_notification(
        ctx, channel=body.channel, recipient=recipient, entity_type=body.entity_type,
        entity_id=body.entity_id, message=msg,
    )
    ctx.db.commit()
    return audit.snapshot(log)
