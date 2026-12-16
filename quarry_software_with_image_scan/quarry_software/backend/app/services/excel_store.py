"""Live Excel workbook storage, template generation, and bulk Excel import."""
import io
import os
import tempfile
import threading
from datetime import date, datetime
from typing import Optional

from fastapi import HTTPException
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import audit
from ..config import settings
from ..models import (Customer, DeliveryChallan, Destination, Driver, Equipment, FuelIssue, FuelPurchase,
                      FuelTank, Invoice, InvoiceItem, Material, Payment, PaymentAllocation, ProductionEntry,
                      Quotation, RateCard, RateCardItem, Site, StockLedger, Stockyard, Tenant, Vehicle,
                      Weighment, utcnow)
from ..numbering import next_number
from ..schemas import CustomerIn, VehicleIn, norm_vehicle

_LOCKS: dict[str, threading.Lock] = {}
_LOCKS_GUARD = threading.Lock()
_STATUS: dict[str, dict] = {}

HDR_FILL = PatternFill("solid", fgColor="1F3A4D")
HDR_FONT = Font(bold=True, color="FFFFFF", size=10)
SUB_FILL = PatternFill("solid", fgColor="E8F0F6")
TITLE_FONT = Font(bold=True, size=13, color="1F3A4D")
BOLD = Font(bold=True)


def _lock_for(path: str) -> threading.Lock:
    with _LOCKS_GUARD:
        if path not in _LOCKS:
            _LOCKS[path] = threading.Lock()
        return _LOCKS[path]


def excel_dir() -> str:
    d = settings.excel_dir or os.path.join(settings.data_dir, "excel")
    os.makedirs(d, exist_ok=True)
    return d


def workbook_path(db: Session, tenant_id: str, site_id: Optional[str]) -> str:
    t = db.get(Tenant, tenant_id)
    s = db.get(Site, site_id) if site_id else None
    tcode = (t.code if t else "TENANT").replace(" ", "_")
    scode = (s.code if s else "ALL").replace(" ", "_")
    return os.path.join(excel_dir(), f"{tcode}_{scode}_QMS.xlsx")


def _style_sheet(ws, *, money_cols: set[int] = (), qty_cols: set[int] = (), freeze="A2"):
    if ws.max_row >= 1:
        for c in ws[1]:
            c.fill = HDR_FILL
            c.font = HDR_FONT
            c.alignment = Alignment(vertical="center")
        ws.auto_filter.ref = f"A1:{get_column_letter(ws.max_column)}{ws.max_row}"
    ws.freeze_panes = freeze
    for row in ws.iter_rows(min_row=2):
        for idx, cell in enumerate(row, 1):
            if idx in money_cols and isinstance(cell.value, (int, float)):
                cell.number_format = "#,##0.00"
            elif idx in qty_cols and isinstance(cell.value, (int, float)):
                cell.number_format = "0.000"
    for col in ws.columns:
        max_len = max((len(str(c.value or "")) for c in col), default=10)
        ws.column_dimensions[col[0].column_letter].width = min(max(max_len + 3, 12), 36)


def build_workbook(db: Session, tenant_id: str, site_id: Optional[str]) -> tuple[Workbook, dict[str, int]]:
    wb = Workbook()
    tenant = db.get(Tenant, tenant_id)
    site = db.get(Site, site_id) if site_id else None
    counts: dict[str, int] = {}

    # Lookup maps
    custs = {c.id: c for c in db.execute(select(Customer).where(Customer.tenant_id == tenant_id)).scalars()}
    mats = {m.id: m for m in db.execute(select(Material).where(Material.tenant_id == tenant_id)).scalars()}
    drvs = {d.id: d.name for d in db.execute(select(Driver).where(Driver.tenant_id == tenant_id)).scalars()}
    dsts = {d.id: d.name for d in db.execute(select(Destination).where(Destination.tenant_id == tenant_id)).scalars()}
    vehs = list(db.execute(select(Vehicle).where(Vehicle.tenant_id == tenant_id).order_by(Vehicle.number)).scalars())
    invs = list(
        db.execute(
            select(Invoice)
            .where(Invoice.tenant_id == tenant_id, *( [Invoice.site_id == site_id] if site_id else [] ))
            .order_by(Invoice.invoice_date.desc(), Invoice.invoice_seq.desc())
        ).scalars()
    )
    inv_no_map = {i.id: i.invoice_no for i in invs}
    inv_date_map = {i.id: i.invoice_date for i in invs}

    weighments = list(
        db.execute(
            select(Weighment)
            .where(Weighment.tenant_id == tenant_id, *( [Weighment.site_id == site_id] if site_id else [] ))
            .order_by(Weighment.created_at.desc())
        ).scalars()
    )
    w_no_map = {w.id: w.ticket_no for w in weighments}

    # 1. Summary (formula-driven)
    ws_sum = wb.active
    ws_sum.title = "Summary"
    ws_sum.append([f"{tenant.name if tenant else 'QMS'} — {site.name if site else 'All Sites'} (Live Excel Ledger)"])
    ws_sum["A1"].font = TITLE_FONT
    ws_sum.append(["Last Synced (UTC)", utcnow().strftime("%Y-%m-%d %H:%M:%S")])
    ws_sum.append([])
    ws_sum.append(["Metric", "Value", "Notes"])
    for c in ws_sum[4]:
        c.fill = HDR_FILL
        c.font = HDR_FONT
    w_last = max(len(weighments) + 1, 2)
    i_last = max(len(invs) + 1, 2)
    pays = list(
        db.execute(
            select(Payment)
            .where(Payment.tenant_id == tenant_id, *( [Payment.site_id == site_id] if site_id else [] ))
            .order_by(Payment.payment_date.desc(), Payment.receipt_seq.desc())
        ).scalars()
    )
    p_last = max(len(pays) + 1, 2)
    c_last = max(len(custs) + 1, 2)

    summary_rows = [
        ("Completed Weighments", f'=COUNTIF(Weighments!R2:R{w_last},"completed")', "Completed tickets"),
        ("Total Dispatched Tonnes", f'=SUMIF(Weighments!R2:R{w_last},"completed",Weighments!L2:L{w_last})', "Net tonnes"),
        ("Manual Weight Tickets", f'=COUNTIF(Weighments!M2:M{w_last},"manual")', "Anti-fraud watch"),
        ("Cancelled Tickets", f'=COUNTIF(Weighments!R2:R{w_last},"cancelled")', "Never reused"),
        ("Total Billed (₹)", f'=SUMIFS(Invoices!L2:L{i_last},Invoices!O2:O{i_last},"<>cancelled")', "Active GST invoices"),
        ("Total Collected (₹)", f'=SUMIFS(Payments!F2:F{p_last},Payments!I2:I{p_last},"<>cancelled")', "Posted receipts"),
        ("Total Outstanding (₹)", f'=SUM(Invoices!N2:N{i_last})', "Unpaid invoice balances"),
        ("Unbilled Dispatch Est. (₹)", f"='Customer Ledger'!I{c_last + 1}" if custs else 0, "Completed tickets pending invoice"),
    ]
    for label, formula, note in summary_rows:
        ws_sum.append([label, formula, note])
    for r in range(5, 5 + len(summary_rows)):
        cell = ws_sum.cell(r, 2)
        if r in (5, 7, 8):
            cell.number_format = "#,##0"
        elif r == 6:
            cell.number_format = "0.000"
        else:
            cell.number_format = "#,##0.00"
    ws_sum.column_dimensions["A"].width = 30
    ws_sum.column_dimensions["B"].width = 20
    ws_sum.column_dimensions["C"].width = 34

    # 2. Weighments
    ws_w = wb.create_sheet("Weighments")
    ws_w.append([
        "Ticket No", "Created At", "Completed At", "Vehicle", "Driver", "Customer", "Material",
        "Destination", "Gross (kg)", "Tare (kg)", "Net (kg)", "Net (t)", "Weight Source",
        "Tare Source", "Rate (₹/t)", "Est Amount (₹)", "Invoice No", "Status", "Flags",
    ])
    for w in weighments:
        ws_w.append([
            w.ticket_no,
            w.created_at.strftime("%Y-%m-%d %H:%M") if w.created_at else "",
            w.completed_at.strftime("%Y-%m-%d %H:%M") if w.completed_at else "",
            w.vehicle_no,
            drvs.get(w.driver_id, ""),
            custs[w.customer_id].name if w.customer_id in custs else "",
            mats[w.material_id].name if w.material_id in mats else "",
            dsts.get(w.destination_id, ""),
            w.gross_weight,
            w.tare_weight,
            w.net_weight,
            round((w.net_weight or 0) / 1000.0, 3) if w.net_weight is not None else None,
            w.weight_source,
            w.tare_source,
            float(w.unit_rate) if w.unit_rate is not None else None,
            float(w.estimated_amount) if w.estimated_amount is not None else None,
            inv_no_map.get(w.invoice_id, ""),
            w.status,
            ", ".join(w.flags or []),
        ])
    _style_sheet(ws_w, money_cols={15, 16}, qty_cols={12})
    counts["weighments"] = len(weighments)

    # 3. Invoices
    ws_i = wb.create_sheet("Invoices")
    ws_i.append([
        "Invoice No", "Invoice Date", "Due Date", "Customer", "GSTIN", "Supply Type",
        "Subtotal (₹)", "CGST (₹)", "SGST (₹)", "IGST (₹)", "Round Off (₹)",
        "Grand Total (₹)", "Paid (₹)", "Balance (₹)", "Status", "E-Way Bill", "IRN",
    ])
    for i in invs:
        ws_i.append([
            i.invoice_no, i.invoice_date.isoformat(), i.due_date.isoformat(), i.customer_name,
            i.customer_gstin or "", i.supply_type, float(i.subtotal), float(i.cgst_total),
            float(i.sgst_total), float(i.igst_total), float(i.round_off), float(i.grand_total),
            float(i.paid_amount), float(i.balance_amount), i.status, i.eway_bill_no or "", i.irn or "",
        ])
    _style_sheet(ws_i, money_cols={7, 8, 9, 10, 11, 12, 13, 14})
    counts["invoices"] = len(invs)

    # 4. Invoice Items
    items = list(
        db.execute(
            select(InvoiceItem)
            .where(InvoiceItem.tenant_id == tenant_id, *( [InvoiceItem.site_id == site_id] if site_id else [] ))
            .order_by(InvoiceItem.created_at.desc())
        ).scalars()
    )
    ws_ii = wb.create_sheet("Invoice Items")
    ws_ii.append([
        "Invoice No", "Invoice Date", "Ticket No", "Material", "HSN", "Qty (t)",
        "Rate (₹/t)", "Tax %", "Taxable (₹)", "CGST (₹)", "SGST (₹)", "IGST (₹)", "Line Total (₹)",
    ])
    for it in items:
        d_inv = inv_date_map.get(it.invoice_id)
        ws_ii.append([
            inv_no_map.get(it.invoice_id, ""),
            d_inv.isoformat() if d_inv else "",
            w_no_map.get(it.weighment_id, ""),
            it.material_name,
            it.hsn_code or "",
            float(it.qty_tonnes),
            float(it.rate),
            float(it.tax_rate),
            float(it.taxable_amount),
            float(it.cgst_amount),
            float(it.sgst_amount),
            float(it.igst_amount),
            float(it.line_total),
        ])
    _style_sheet(ws_ii, money_cols={7, 9, 10, 11, 12, 13}, qty_cols={6})
    counts["invoice_items"] = len(items)

    # 5. Payments
    ws_p = wb.create_sheet("Payments")
    ws_p.append([
        "Receipt No", "Payment Date", "Customer", "Mode", "Reference",
        "Amount (₹)", "Allocated (₹)", "Unallocated (₹)", "Status", "Remarks",
    ])
    for p in pays:
        ws_p.append([
            p.receipt_no, p.payment_date.isoformat(),
            custs[p.customer_id].name if p.customer_id in custs else "",
            p.mode, p.reference or "", float(p.amount), float(p.allocated_amount),
            float(p.unallocated_amount), p.status, p.remarks or "",
        ])
    _style_sheet(ws_p, money_cols={6, 7, 8})
    counts["payments"] = len(pays)

    # 6. Customer Ledger
    ws_cl = wb.create_sheet("Customer Ledger")
    ws_cl.append([
        "Customer", "Type", "Phone", "GSTIN", "Credit Limit (₹)", "Credit Days",
        "Total Billed (₹)", "Total Paid (₹)", "Unbilled Dispatch (₹)", "Outstanding (₹)",
        "0-30 Days", "31-60 Days", "61-90 Days", "90+ Days",
    ])
    today = date.today()
    for c in sorted(custs.values(), key=lambda x: x.name):
        c_invs = [i for i in invs if i.customer_id == c.id and i.status != "cancelled"]
        c_pays = [p for p in pays if p.customer_id == c.id and p.status != "cancelled"]
        billed = round(sum(float(i.grand_total) for i in c_invs), 2)
        paid = round(sum(float(p.amount) for p in c_pays), 2)
        unbilled = round(sum(float(w.estimated_amount or 0) for w in weighments
                             if w.customer_id == c.id and w.status == "completed" and not w.invoice_id), 2)
        outstanding = round(sum(float(i.balance_amount) for i in c_invs), 2)
        b0 = b30 = b60 = b90 = 0.0
        for i in c_invs:
            bal = float(i.balance_amount)
            if bal <= 0:
                continue
            age = (today - i.invoice_date).days
            if age <= 30:
                b0 += bal
            elif age <= 60:
                b30 += bal
            elif age <= 90:
                b60 += bal
            else:
                b90 += bal
        ws_cl.append([
            c.name, c.type, c.phone or "", c.gstin or "", float(c.credit_limit or 0), c.credit_days,
            billed, paid, unbilled, outstanding, round(b0, 2), round(b30, 2), round(b60, 2), round(b90, 2),
        ])
    if custs:
        last = len(custs) + 1
        ws_cl.append([
            "TOTAL", "", "", "", "", "",
            f"=SUM(G2:G{last})", f"=SUM(H2:H{last})", f"=SUM(I2:I{last})", f"=SUM(J2:J{last})",
            f"=SUM(K2:K{last})", f"=SUM(L2:L{last})", f"=SUM(M2:M{last})", f"=SUM(N2:N{last})",
        ])
        for cell in ws_cl[ws_cl.max_row]:
            cell.font = BOLD
            cell.fill = SUB_FILL
    _style_sheet(ws_cl, money_cols={5, 7, 8, 9, 10, 11, 12, 13, 14})
    counts["customers"] = len(custs)

    # 7. Quotations & Challans
    ws_qc = wb.create_sheet("Quotations & Challans")
    ws_qc.append(["Doc Type", "Doc No", "Date", "Customer", "Vehicle / Ref", "Total (₹)", "Status"])
    quotes = list(db.execute(select(Quotation).where(
        Quotation.tenant_id == tenant_id, *( [Quotation.site_id == site_id] if site_id else [] ))
        .order_by(Quotation.quote_date.desc())).scalars())
    challans = list(db.execute(select(DeliveryChallan).where(
        DeliveryChallan.tenant_id == tenant_id, *( [DeliveryChallan.site_id == site_id] if site_id else [] ))
        .order_by(DeliveryChallan.challan_date.desc())).scalars())
    for q in quotes:
        ws_qc.append(["Quotation", q.quote_no, q.quote_date.isoformat(),
                      custs[q.customer_id].name if q.customer_id in custs else "",
                      q.remarks or "", float(q.grand_total), q.status])
    for ch in challans:
        ws_qc.append(["Challan", ch.challan_no, ch.challan_date.isoformat(),
                      custs[ch.customer_id].name if ch.customer_id in custs else "",
                      ch.vehicle_no or "", float(ch.amount), ch.status])
    _style_sheet(ws_qc, money_cols={6})
    counts["quotations_challans"] = len(quotes) + len(challans)

    # 8. Masters & Rates
    ws_m = wb.create_sheet("Masters & Rates")
    ws_m.append(["Kind", "Code / Number", "Name", "HSN / Type / Phone", "Default Rate (₹/t)", "Status"])
    default_rates: dict[str, float] = {}
    rc_stmt = (
        select(RateCardItem, RateCard)
        .join(RateCard, RateCard.id == RateCardItem.rate_card_id)
        .where(RateCard.tenant_id == tenant_id, RateCard.status == "active", RateCard.customer_id.is_(None))
        .order_by(RateCardItem.effective_from.desc())
    )
    for rci, _ in db.execute(rc_stmt).all():
        default_rates.setdefault(rci.material_id, float(rci.rate))
    for m in sorted(mats.values(), key=lambda x: x.code):
        ws_m.append(["Material", m.code, m.name, m.hsn_code or "", default_rates.get(m.id), m.status])
    for v in vehs:
        ws_m.append(["Vehicle", v.number, v.owner_name or "", f"{v.type or ''} (cap {v.capacity_kg or '-'} kg)", v.default_tare_weight, v.status])
    _style_sheet(ws_m, money_cols={5})
    counts["masters"] = len(mats) + len(vehs)

    # 9. Stock Summary (Phase 3)
    from . import stock_service
    ws_s = wb.create_sheet("Stock Summary")
    ws_s.append(["Material Code", "Material", "Stockyard", "Balance (t)"])
    stk_rows = stock_service.stock_summary_rows(db, tenant_id, site_id)
    for r in stk_rows:
        ws_s.append([r["material_code"], r["material_name"], r["stockyard_name"], r["balance_tonnes"]])
    _style_sheet(ws_s, qty_cols={4})
    counts["stock_items"] = len(stk_rows)

    # 10. Production (Phase 3)
    ws_pr = wb.create_sheet("Production")
    ws_pr.append(["Date", "Shift", "Raw Fed (t)", "Run Hours", "Total Output (t)", "Yield %", "Status", "Remarks"])
    prods = list(db.execute(select(ProductionEntry).where(
        ProductionEntry.tenant_id == tenant_id, *([ProductionEntry.site_id == site_id] if site_id else [])
    ).order_by(ProductionEntry.prod_date.desc())).scalars())
    for pr in prods:
        ws_pr.append([pr.prod_date.isoformat(), pr.shift, float(pr.raw_material_fed_tonnes),
                      float(pr.crusher_run_hours), float(pr.total_output_tonnes), float(pr.yield_pct),
                      pr.status, pr.remarks or ""])
    _style_sheet(ws_pr, qty_cols={3, 5})
    counts["production"] = len(prods)

    # 11. Fuel Log (Phase 3)
    ws_f = wb.create_sheet("Fuel Log")
    ws_f.append(["Type", "Date", "Tank", "Asset", "Litres", "Amount / Meter", "Efficiency", "Abnormal", "Status"])
    tanks = {t.id: t.name for t in db.execute(select(FuelTank).where(FuelTank.tenant_id == tenant_id)).scalars()}
    vehs_map = {v.id: v.number for v in vehs}
    eqs_map = {e.id: e.name for e in db.execute(select(Equipment).where(Equipment.tenant_id == tenant_id)).scalars()}
    fpurch = list(db.execute(select(FuelPurchase).where(
        FuelPurchase.tenant_id == tenant_id, *([FuelPurchase.site_id == site_id] if site_id else [])
    ).order_by(FuelPurchase.purchase_date.desc())).scalars())
    fiss = list(db.execute(select(FuelIssue).where(
        FuelIssue.tenant_id == tenant_id, *([FuelIssue.site_id == site_id] if site_id else [])
    ).order_by(FuelIssue.issue_date.desc())).scalars())
    for fp in fpurch:
        ws_f.append(["Purchase", fp.purchase_date.isoformat(), tanks.get(fp.tank_id, ""), fp.supplier_name or "",
                     float(fp.litres), float(fp.total_amount), "", "", fp.status])
    for fi in fiss:
        asset = vehs_map.get(fi.vehicle_id) or eqs_map.get(fi.equipment_id) or ""
        eff = f"{float(fi.efficiency_value)} {fi.efficiency_unit}" if fi.efficiency_value is not None else ""
        ws_f.append(["Issue", fi.issue_date.isoformat(), tanks.get(fi.tank_id, ""), asset,
                     float(fi.litres), float(fi.meter_reading) if fi.meter_reading is not None else "",
                     eff, "YES" if fi.is_abnormal else "", fi.status])
    _style_sheet(ws_f, money_cols={5})
    counts["fuel_logs"] = len(fpurch) + len(fiss)

    return wb, counts


def sync_site_workbook(db: Session, tenant_id: str, site_id: Optional[str]) -> dict:
    path = workbook_path(db, tenant_id, site_id)
    wb, counts = build_workbook(db, tenant_id, site_id)
    lock = _lock_for(path)
    locked = False
    written_path = path
    with lock:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=".qms_", suffix=".xlsx", dir=os.path.dirname(path))
        os.close(fd)
        try:
            wb.save(tmp)
            try:
                os.replace(tmp, path)
            except PermissionError:
                # If the user currently has the file open in Microsoft Excel, write a shadow copy cleanly.
                locked = True
                written_path = path.replace(".xlsx", ".pending.xlsx")
                os.replace(tmp, written_path)
        finally:
            if os.path.exists(tmp):
                os.remove(tmp)
    info = {
        "enabled": settings.excel_enabled,
        "path": path,
        "written_path": written_path,
        "locked_by_excel": locked,
        "size_bytes": os.path.getsize(written_path) if os.path.exists(written_path) else 0,
        "last_synced_at": utcnow().isoformat(),
        "counts": counts,
    }
    _STATUS[f"{tenant_id}:{site_id}"] = info
    return info


def sync_site_workbook_safe(db: Session, tenant_id: str, site_id: Optional[str]) -> Optional[dict]:
    if not settings.excel_enabled:
        return None
    try:
        return sync_site_workbook(db, tenant_id, site_id)
    except Exception:
        return None


def get_status(db: Session, tenant_id: str, site_id: Optional[str]) -> dict:
    key = f"{tenant_id}:{site_id}"
    if key in _STATUS and os.path.exists(_STATUS[key]["path"]):
        return _STATUS[key]
    path = workbook_path(db, tenant_id, site_id)
    exists = os.path.exists(path)
    return {
        "enabled": settings.excel_enabled,
        "path": path,
        "written_path": path if exists else None,
        "locked_by_excel": False,
        "size_bytes": os.path.getsize(path) if exists else 0,
        "last_synced_at": datetime.utcfromtimestamp(os.path.getmtime(path)).isoformat() if exists else None,
        "counts": {},
    }


def workbook_bytes(db: Session, tenant_id: str, site_id: Optional[str]) -> tuple[bytes, str]:
    info = sync_site_workbook(db, tenant_id, site_id)
    with open(info["written_path"], "rb") as f:
        return f.read(), os.path.basename(info["path"])


# ------------------------------------------------------------------ Templates & Import
TEMPLATES = {
    "customers": (
        ["name", "phone", "gstin", "address", "type", "credit_limit", "credit_days"],
        [["Balaji Infra", "9840011223", "33AAACB1234F1Z2", "Madurai", "credit", 250000, 15]],
    ),
    "vehicles": (
        ["number", "type", "owner_name", "capacity_kg", "default_tare_weight"],
        [["TN72EF4321", "Tipper", "Balaji Transports", 22000, 8800]],
    ),
    "rates": (
        ["rate_card_name", "customer_name", "material_code", "rate", "effective_from", "effective_to"],
        [["Standard Rates", "", "20MM", 820, date.today().isoformat(), ""]],
    ),
    "payments": (
        ["customer_name", "payment_date", "amount", "mode", "reference", "remarks"],
        [["Sri Murugan Constructions", date.today().isoformat(), 50000, "upi", "UPI-REF-001", "Excel import"]],
    ),
}


def template_bytes(kind: str) -> bytes:
    if kind not in TEMPLATES:
        raise HTTPException(404, f"Unknown template: {kind}")
    headers, sample = TEMPLATES[kind]
    wb = Workbook()
    ws = wb.active
    ws.title = kind.title()
    ws.append(headers)
    for row in sample:
        ws.append(row)
    _style_sheet(ws)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def import_excel(ctx, kind: str, data: bytes) -> dict:
    if kind not in TEMPLATES:
        raise HTTPException(404, f"Unknown import kind: {kind}")
    try:
        wb = load_workbook(io.BytesIO(data), data_only=True)
    except Exception as e:
        raise HTTPException(422, f"Invalid Excel file: {e}")
    ws = wb.active
    rows = list(ws.iter_rows(values_only=True))
    if len(rows) < 2:
        return {"kind": kind, "imported": 0, "updated": 0, "skipped": 0, "errors": []}
    headers = [str(h or "").strip().lower() for h in rows[0]]
    imported = updated = 0
    errors: list[dict] = []

    def row_dict(vals):
        return {headers[i]: vals[i] for i in range(min(len(headers), len(vals))) if headers[i]}

    for idx, raw in enumerate(rows[1:], 2):
        if not any(v is not None and str(v).strip() != "" for v in raw):
            continue
        r = row_dict(raw)
        try:
            if kind == "customers":
                name = str(r.get("name") or "").strip()
                if not name:
                    raise ValueError("name is required")
                payload = CustomerIn(
                    name=name,
                    phone=str(r["phone"]).strip() if r.get("phone") else None,
                    gstin=str(r["gstin"]).strip().upper() if r.get("gstin") else None,
                    address=str(r["address"]).strip() if r.get("address") else None,
                    type=str(r.get("type") or "cash").strip().lower(),
                    credit_limit=float(r.get("credit_limit") or 0),
                    credit_days=int(r.get("credit_days") or 0),
                )
                existing = ctx.db.execute(
                    select(Customer).where(Customer.tenant_id == ctx.tenant_id, Customer.name == payload.name)
                ).scalar_one_or_none()
                if existing:
                    audit.update(ctx, existing, payload.model_dump())
                    updated += 1
                else:
                    audit.create(ctx, Customer, **payload.model_dump())
                    imported += 1

            elif kind == "vehicles":
                payload = VehicleIn(
                    number=str(r.get("number") or "").strip(),
                    type=str(r["type"]).strip() if r.get("type") else None,
                    owner_name=str(r["owner_name"]).strip() if r.get("owner_name") else None,
                    capacity_kg=int(r["capacity_kg"]) if r.get("capacity_kg") not in (None, "") else None,
                    default_tare_weight=int(r["default_tare_weight"]) if r.get("default_tare_weight") not in (None, "") else None,
                )
                existing = ctx.db.execute(
                    select(Vehicle).where(Vehicle.tenant_id == ctx.tenant_id, Vehicle.number == norm_vehicle(payload.number))
                ).scalar_one_or_none()
                if existing:
                    ch = payload.model_dump(exclude={"number"})
                    if ch.get("default_tare_weight") is not None:
                        ch["tare_updated_at"] = utcnow()
                    audit.update(ctx, existing, ch)
                    updated += 1
                else:
                    kw = payload.model_dump()
                    if kw.get("default_tare_weight") is not None:
                        kw["tare_updated_at"] = utcnow()
                    audit.create(ctx, Vehicle, **kw)
                    imported += 1

            elif kind == "rates":
                card_name = str(r.get("rate_card_name") or "Standard Rates").strip()
                cust_name = str(r.get("customer_name") or "").strip()
                mat_code = str(r.get("material_code") or "").strip().upper()
                rate_val = float(r.get("rate") or 0)
                if rate_val <= 0 or not mat_code:
                    raise ValueError("material_code and positive rate are required")
                mat = ctx.db.execute(
                    select(Material).where(Material.tenant_id == ctx.tenant_id, Material.code == mat_code)
                ).scalar_one_or_none()
                if not mat:
                    raise ValueError(f"Unknown material_code '{mat_code}'")
                cust_id = None
                if cust_name:
                    cust = ctx.db.execute(
                        select(Customer).where(Customer.tenant_id == ctx.tenant_id, Customer.name == cust_name)
                    ).scalar_one_or_none()
                    if not cust:
                        raise ValueError(f"Unknown customer '{cust_name}'")
                    cust_id = cust.id
                card = ctx.db.execute(
                    select(RateCard).where(
                        RateCard.tenant_id == ctx.tenant_id,
                        RateCard.name == card_name,
                        RateCard.customer_id == cust_id if cust_id else RateCard.customer_id.is_(None),
                    )
                ).scalar_one_or_none()
                if not card:
                    card = audit.create(ctx, RateCard, name=card_name, customer_id=cust_id)
                eff_from = _parse_date(r.get("effective_from")) or date.today()
                eff_to = _parse_date(r.get("effective_to"))
                existing_item = ctx.db.execute(
                    select(RateCardItem).where(
                        RateCardItem.rate_card_id == card.id,
                        RateCardItem.material_id == mat.id,
                        RateCardItem.effective_from == eff_from,
                    )
                ).scalar_one_or_none()
                if existing_item:
                    audit.update(ctx, existing_item, {"rate": rate_val, "effective_to": eff_to})
                    updated += 1
                else:
                    audit.create(ctx, RateCardItem, rate_card_id=card.id, material_id=mat.id,
                                 rate=rate_val, effective_from=eff_from, effective_to=eff_to)
                    imported += 1

            elif kind == "payments":
                cust_name = str(r.get("customer_name") or "").strip()
                cust = ctx.db.execute(
                    select(Customer).where(Customer.tenant_id == ctx.tenant_id, Customer.name == cust_name)
                ).scalar_one_or_none()
                if not cust:
                    raise ValueError(f"Unknown customer '{cust_name}'")
                amt = round(float(r.get("amount") or 0), 2)
                if amt <= 0:
                    raise ValueError("amount must be > 0")
                pdate = _parse_date(r.get("payment_date")) or date.today()
                mode = str(r.get("mode") or "cash").strip().lower()
                if mode not in ("cash", "upi", "cheque", "bank"):
                    raise ValueError(f"Invalid mode '{mode}'")
                ref = str(r["reference"]).strip() if r.get("reference") else None
                site = ctx.db.get(Site, ctx.site_id)
                rno, rseq = next_number(ctx.db, ctx.tenant_id, ctx.site_id, "receipt",
                                       f"RCP-{site.code}-", pdate)
                pay = audit.create(
                    ctx, Payment, receipt_no=rno, receipt_seq=rseq, payment_date=pdate,
                    customer_id=cust.id, amount=amt, allocated_amount=0, unallocated_amount=amt,
                    mode=mode, reference=ref, remarks=str(r.get("remarks") or "Excel import"), status="posted",
                )
                _auto_allocate_fifo(ctx, pay)
                imported += 1
        except Exception as e:
            errors.append({"row": idx, "error": str(e)})

    ctx.db.commit()
    sync_site_workbook_safe(ctx.db, ctx.tenant_id, ctx.site_id)
    return {"kind": kind, "imported": imported, "updated": updated, "errors": errors}


def _parse_date(val) -> Optional[date]:
    if val in (None, ""):
        return None
    if isinstance(val, datetime):
        return val.date()
    if isinstance(val, date):
        return val
    return date.fromisoformat(str(val).strip()[:10])


def _auto_allocate_fifo(ctx, pay: Payment):
    rem = float(pay.unallocated_amount)
    if rem <= 0:
        return
    open_invs = ctx.db.execute(
        select(Invoice)
        .where(Invoice.tenant_id == ctx.tenant_id, Invoice.customer_id == pay.customer_id,
               Invoice.status.in_(["issued", "partial"]), Invoice.balance_amount > 0)
        .order_by(Invoice.invoice_date, Invoice.invoice_seq)
    ).scalars().all()
    for inv in open_invs:
        if rem <= 0:
            break
        bal = float(inv.balance_amount)
        take = round(min(rem, bal), 2)
        if take <= 0:
            continue
        audit.create(ctx, PaymentAllocation, payment_id=pay.id, invoice_id=inv.id, amount=take, status="active")
        new_paid = round(float(inv.paid_amount) + take, 2)
        new_bal = round(float(inv.grand_total) - new_paid, 2)
        new_status = "paid" if new_bal <= 0 else "partial"
        audit.update(ctx, inv, {"paid_amount": new_paid, "balance_amount": max(0.0, new_bal), "status": new_status},
                     action="invoice_payment")
        rem = round(rem - take, 2)
    audit.update(ctx, pay, {
        "allocated_amount": round(float(pay.amount) - rem, 2),
        "unallocated_amount": rem,
    }, action="payment_allocated")
