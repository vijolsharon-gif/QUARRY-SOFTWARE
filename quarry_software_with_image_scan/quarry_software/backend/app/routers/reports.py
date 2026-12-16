import io
from collections import defaultdict
from datetime import date, datetime, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from sqlalchemy import func, select

from ..deps import Ctx, require
from ..models import (AuditLog, Customer, ElectricityReading, Equipment, Expense, FuelIssue, FuelPurchase, FuelTank,
                      Invoice, InvoiceItem, LeaseLicence, MaintenanceTicket, Payment, Payslip, Permit, ProductionEntry,
                      ServiceSchedule, Site, SpareIssue, SparePart, Vehicle, Weighment)
from ..services import credit, stock_service
from .billing import customer_ledger as _customer_ledger_json
from .weighbridge import day_bounds, get_setting, local_today, serialize, site_of

router = APIRouter(prefix="/reports", tags=["reports"])
dashboard_router = APIRouter(tags=["dashboard"])


def _t(kg):
    return round((kg or 0) / 1000, 3)


@router.get("/daily-dispatch")
def daily_dispatch(on: Optional[date] = None, format: str = Query("json", pattern="^(json|xlsx|pdf)$"),
                   ctx: Ctx = Depends(require("report.view"))):
    d = on or local_today(ctx)
    lo, hi = day_bounds(ctx, d)
    rows = ctx.db.execute(select(Weighment).where(
        Weighment.tenant_id == ctx.tenant_id, Weighment.site_id == ctx.site_id,
        Weighment.created_at >= lo, Weighment.created_at < hi).order_by(Weighment.created_at)).scalars().all()
    data = serialize(ctx, rows)
    done = [r for r in data if r["status"] == "completed"]

    def group(key):
        g = defaultdict(lambda: {"trips": 0, "kg": 0})
        for r in done:
            g[r[key] or "-"]["trips"] += 1
            g[r[key] or "-"]["kg"] += r["net_weight"] or 0
        return [{"name": k, "trips": v["trips"], "tonnes": _t(v["kg"])} for k, v in sorted(g.items())]

    rep = {
        "date": d.isoformat(), "site": site_of(ctx).name,
        "totals": {"trips": len(done), "tonnes": _t(sum(r["net_weight"] or 0 for r in done)),
                   "open": sum(r["status"] == "open" for r in data),
                   "cancelled": sum(r["status"] == "cancelled" for r in data),
                   "manual_weights": sum(r["weight_source"] == "manual" for r in done)},
        "by_material": group("material"), "by_customer": group("customer"), "by_vehicle": group("vehicle_no"),
        "tickets": [{"ticket_no": r["ticket_no"], "time": r["completed_at"].strftime("%H:%M") if r["completed_at"] else "",
                     "vehicle": r["vehicle_no"], "customer": r["customer"], "material": r["material"],
                     "gross": r["gross_weight"], "tare": r["tare_weight"], "net": r["net_weight"],
                     "source": r["weight_source"], "status": r["status"]} for r in data],
    }
    if format == "xlsx":
        return Response(_xlsx(rep), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": f'attachment; filename="dispatch-{d}.xlsx"'})
    if format == "pdf":
        return Response(_pdf(rep), media_type="application/pdf",
                        headers={"Content-Disposition": f'attachment; filename="dispatch-{d}.pdf"'})
    return rep


def _xlsx(rep) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Font
    wb = Workbook()
    ws = wb.active
    ws.title = "Summary"
    ws.append([f"Daily Dispatch - {rep['site']} - {rep['date']}"]); ws["A1"].font = Font(bold=True, size=13)
    ws.append([]); ws.append(["Trips", rep["totals"]["trips"]]); ws.append(["Tonnes", rep["totals"]["tonnes"]])
    for title, key in (("Material", "by_material"), ("Customer", "by_customer"), ("Vehicle", "by_vehicle")):
        ws.append([]); ws.append([title, "Trips", "Tonnes"])
        for c in ws[ws.max_row]:
            c.font = Font(bold=True)
        for r in rep[key]:
            ws.append([r["name"], r["trips"], r["tonnes"]])
    t = wb.create_sheet("Tickets")
    t.append(["Ticket", "Time", "Vehicle", "Customer", "Material", "Gross kg", "Tare kg", "Net kg", "Source", "Status"])
    for c in t[1]:
        c.font = Font(bold=True)
    for r in rep["tickets"]:
        t.append([r["ticket_no"], r["time"], r["vehicle"], r["customer"], r["material"], r["gross"], r["tare"],
                  r["net"], r["source"], r["status"]])
    for sh in wb.worksheets:
        for col in sh.columns:
            sh.column_dimensions[col[0].column_letter].width = 18
    buf = io.BytesIO(); wb.save(buf)
    return buf.getvalue()


def _pdf(rep) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=landscape(A4), leftMargin=24, rightMargin=24, topMargin=24, bottomMargin=24)
    st = getSampleStyleSheet()
    tstyle = TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1f3a4d")),
                         ("TEXTCOLOR", (0, 0), (-1, 0), colors.white), ("FONTSIZE", (0, 0), (-1, -1), 8),
                         ("GRID", (0, 0), (-1, -1), 0.25, colors.grey)])
    el = [Paragraph(f"Daily Dispatch Report - {rep['site']} - {rep['date']}", st["Title"]),
          Paragraph(f"Trips: {rep['totals']['trips']} &nbsp; Tonnes: {rep['totals']['tonnes']} &nbsp; "
                    f"Cancelled: {rep['totals']['cancelled']} &nbsp; Manual weights: {rep['totals']['manual_weights']}", st["Normal"]),
          Spacer(1, 8)]
    mat = [["Material", "Trips", "Tonnes"]] + [[r["name"], r["trips"], r["tonnes"]] for r in rep["by_material"]]
    el += [Table(mat, style=tstyle, hAlign="LEFT"), Spacer(1, 10)]
    tk = [["Ticket", "Time", "Vehicle", "Customer", "Material", "Gross", "Tare", "Net", "Src", "Status"]]
    tk += [[r["ticket_no"], r["time"], r["vehicle"], (r["customer"] or "")[:22], r["material"], r["gross"], r["tare"],
            r["net"], r["source"], r["status"]] for r in rep["tickets"]]
    el.append(Table(tk, style=tstyle, repeatRows=1))
    doc.build(el)
    return buf.getvalue()


@router.get("/alerts")
def alerts(date_from: Optional[date] = None, date_to: Optional[date] = None,
           ctx: Ctx = Depends(require("report.view"))):
    """Phase-1 anti-fraud signals: manual weights, cancellations, zero-value, busy vehicles, tare churn."""
    d1, d2 = date_from or local_today(ctx), date_to or local_today(ctx)
    lo, hi = day_bounds(ctx, d1)[0], day_bounds(ctx, d2)[1]
    base = [Weighment.tenant_id == ctx.tenant_id, Weighment.site_id == ctx.site_id,
            Weighment.created_at >= lo, Weighment.created_at < hi]
    out = []
    for w in ctx.db.execute(select(Weighment).where(*base)).scalars():
        fl = w.flags or []
        for f, sev, msg in (("manual_weight", "high", "Manual weight entered"), ("cancelled", "high", "Ticket cancelled"),
                            ("credit_override", "high", "Credit limit overridden"),
                            ("zero_value", "high", "Zero net weight"), ("overload", "medium", "Net above vehicle capacity"),
                            ("photo_missing", "medium", "No camera photo captured")):
            if f in fl:
                extra = (f": {w.manual_reason}" if f == "manual_weight" else
                         f": {w.cancel_reason}" if f == "cancelled" else
                         f": {w.credit_override_reason}" if f == "credit_override" else "")
                out.append({"type": f, "severity": sev, "ticket_no": w.ticket_no, "vehicle": w.vehicle_no,
                            "message": msg + extra,
                            "at": w.created_at.isoformat()})
    limit = get_setting(ctx, "alert.max_trips_per_vehicle_day", 6)
    q = (select(Weighment.vehicle_no, func.count()).where(*base, Weighment.status != "cancelled")
         .group_by(Weighment.vehicle_no).having(func.count() > limit))
    for veh, n in ctx.db.execute(q):
        out.append({"type": "frequent_vehicle", "severity": "medium", "ticket_no": None, "vehicle": veh,
                    "message": f"{n} tickets in period (limit {limit})", "at": hi.isoformat()})
    tq = (select(AuditLog.record_id, func.count()).where(
        AuditLog.tenant_id == ctx.tenant_id, AuditLog.action == "tare_update", AuditLog.timestamp >= lo,
        AuditLog.timestamp < hi).group_by(AuditLog.record_id).having(func.count() >= 3))
    for rid, n in ctx.db.execute(tq):
        out.append({"type": "tare_changes", "severity": "medium", "ticket_no": None, "vehicle": rid,
                    "message": f"Stored tare changed {n} times in period", "at": hi.isoformat()})

    # Phase 3 anti-fraud & operational alerts: abnormal fuel, low tank, negative stock
    fq = ctx.db.execute(select(FuelIssue).where(
        FuelIssue.tenant_id == ctx.tenant_id, FuelIssue.site_id == ctx.site_id,
        FuelIssue.status == "posted", FuelIssue.is_abnormal.is_(True),
        FuelIssue.issue_date >= d1, FuelIssue.issue_date <= d2,
    )).scalars().all()
    for f in fq:
        out.append({"type": "fuel_abnormal", "severity": "high", "ticket_no": None,
                    "vehicle": f.vehicle_id or f.equipment_id,
                    "message": f"Abnormal fuel issue ({float(f.litres):.1f} L): {f.abnormal_reason or 'check consumption'}",
                    "at": f.created_at.isoformat()})
    for tk in ctx.db.execute(select(FuelTank).where(
        FuelTank.tenant_id == ctx.tenant_id, FuelTank.site_id == ctx.site_id, FuelTank.status == "active"
    )).scalars():
        if float(tk.current_stock_litres) <= float(tk.low_level_litres):
            out.append({"type": "low_fuel_tank", "severity": "medium", "ticket_no": None, "vehicle": tk.name,
                        "message": f"Fuel tank {tk.name} low: {float(tk.current_stock_litres):.1f} L remaining",
                        "at": hi.isoformat()})
    for sr in stock_service.stock_summary_rows(ctx.db, ctx.tenant_id, ctx.site_id):
        if sr["balance_tonnes"] < 0:
            out.append({"type": "stock_mismatch", "severity": "high", "ticket_no": None,
                        "vehicle": f"{sr['material_code']} @ {sr['stockyard_name']}",
                        "message": f"Negative stock balance ({sr['balance_tonnes']:.3f} t) — production entry missing or unrecorded adjustment",
                        "at": hi.isoformat()})

    # Phase 4 & 5 alerts: service due, low spares, expiring licences
    eqs_map = {e.id: e for e in ctx.db.execute(select(Equipment).where(Equipment.tenant_id == ctx.tenant_id)).scalars()}
    for sch in ctx.db.execute(select(ServiceSchedule).where(
        ServiceSchedule.tenant_id == ctx.tenant_id, ServiceSchedule.site_id == ctx.site_id, ServiceSchedule.status == "active"
    )).scalars():
        eq = eqs_map.get(sch.equipment_id)
        if eq and float(eq.hour_meter) >= float(sch.next_service_hours):
            out.append({"type": "service_due", "severity": "medium", "ticket_no": None, "vehicle": eq.name,
                        "message": f"{sch.service_name} due ({float(eq.hour_meter):.0f} >= {float(sch.next_service_hours):.0f} hrs)",
                        "at": hi.isoformat()})
    for sp in ctx.db.execute(select(SparePart).where(
        SparePart.tenant_id == ctx.tenant_id, SparePart.site_id == ctx.site_id, SparePart.status == "active"
    )).scalars():
        if float(sp.current_stock) <= float(sp.min_stock):
            out.append({"type": "low_spare", "severity": "medium", "ticket_no": None, "vehicle": sp.code,
                        "message": f"Low spare stock: {sp.name} ({float(sp.current_stock)} {sp.unit})",
                        "at": hi.isoformat()})
    today = local_today(ctx)
    for lic in ctx.db.execute(select(LeaseLicence).where(
        LeaseLicence.tenant_id == ctx.tenant_id, LeaseLicence.site_id == ctx.site_id, LeaseLicence.status == "active"
    )).scalars():
        days_left = (lic.expiry_date - today).days
        if days_left <= lic.reminder_days:
            out.append({"type": "licence_expiring", "severity": "high" if days_left <= 7 else "medium",
                        "ticket_no": lic.licence_no, "vehicle": lic.licence_type,
                        "message": f"Licence {lic.licence_no} expires in {days_left} days ({lic.expiry_date})",
                        "at": hi.isoformat()})

    return sorted(out, key=lambda a: a["at"], reverse=True)


@router.get("/audit-log")
def audit_log(table: Optional[str] = None, record_id: Optional[str] = None, limit: int = Query(100, le=500),
              ctx: Ctx = Depends(require("audit.view"))):
    stmt = select(AuditLog).where(AuditLog.tenant_id == ctx.tenant_id)
    if table:
        stmt = stmt.where(AuditLog.table_name == table)
    if record_id:
        stmt = stmt.where(AuditLog.record_id == record_id)
    rows = ctx.db.execute(stmt.order_by(AuditLog.timestamp.desc()).limit(limit)).scalars()
    return [{"id": r.id, "action": r.action, "table": r.table_name, "record_id": r.record_id, "user_id": r.user_id,
             "old": r.old_value, "new": r.new_value, "at": r.timestamp.isoformat(), "ip": r.ip,
             "device_id": r.device_id} for r in rows]


# ----------------------------------------------------------- Phase 2 reports
@router.get("/outstanding")
def outstanding_report(format: str = Query("json", pattern="^(json|xlsx|pdf)$"),
                       ctx: Ctx = Depends(require("report.view", "billing.read"))):
    today = local_today(ctx)
    custs = ctx.db.execute(
        select(Customer).where(Customer.tenant_id == ctx.tenant_id).order_by(Customer.name)
    ).scalars().all()
    invs = ctx.db.execute(
        select(Invoice).where(
            Invoice.tenant_id == ctx.tenant_id, Invoice.site_id == ctx.site_id,
            Invoice.status.in_(["issued", "partial"]), Invoice.balance_amount > 0,
        )
    ).scalars().all()
    unbilled = ctx.db.execute(
        select(Weighment.customer_id, func.coalesce(func.sum(Weighment.estimated_amount), 0))
        .where(
            Weighment.tenant_id == ctx.tenant_id, Weighment.site_id == ctx.site_id,
            Weighment.status == "completed", Weighment.invoice_id.is_(None),
        )
        .group_by(Weighment.customer_id)
    ).all()
    unbilled_map = {cid: round(float(amt), 2) for cid, amt in unbilled if cid}
    by_cust: dict[str, list[Invoice]] = defaultdict(list)
    for inv in invs:
        by_cust[inv.customer_id].append(inv)

    rows = []
    totals = {"outstanding": 0.0, "overdue": 0.0, "unbilled": 0.0, "b0_30": 0.0, "b31_60": 0.0, "b61_90": 0.0, "b90_plus": 0.0}
    for c in custs:
        cinvs = by_cust.get(c.id, [])
        unb = unbilled_map.get(c.id, 0.0)
        if not cinvs and unb <= 0:
            continue
        b0 = b30 = b60 = b90 = overdue = out = 0.0
        for i in cinvs:
            bal = float(i.balance_amount)
            out += bal
            if i.due_date < today:
                overdue += bal
            age = (today - i.invoice_date).days
            if age <= 30:
                b0 += bal
            elif age <= 60:
                b30 += bal
            elif age <= 90:
                b60 += bal
            else:
                b90 += bal
        rec = {
            "customer_id": c.id, "customer_name": c.name, "type": c.type, "phone": c.phone or "",
            "credit_limit": float(c.credit_limit or 0), "credit_days": c.credit_days,
            "outstanding": round(out, 2), "overdue": round(overdue, 2), "unbilled": unb,
            "b0_30": round(b0, 2), "b31_60": round(b30, 2), "b61_90": round(b60, 2), "b90_plus": round(b90, 2),
        }
        rows.append(rec)
        for k in totals:
            totals[k] = round(totals[k] + rec[k], 2)

    rep = {"date": today.isoformat(), "site": site_of(ctx).name, "totals": totals, "customers": rows}
    if format == "xlsx":
        return Response(_outstanding_xlsx(rep),
                        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": f'attachment; filename="outstanding-{today}.xlsx"'})
    if format == "pdf":
        return Response(_outstanding_pdf(rep), media_type="application/pdf",
                        headers={"Content-Disposition": f'attachment; filename="outstanding-{today}.pdf"'})
    return rep


def _outstanding_xlsx(rep: dict) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Font
    wb = Workbook()
    ws = wb.active
    ws.title = "Outstanding Ageing"
    ws.append([f"Outstanding & Ageing - {rep['site']} - {rep['date']}"]); ws["A1"].font = Font(bold=True, size=13)
    ws.append(["Customer", "Type", "Phone", "Credit Limit", "Outstanding", "Overdue", "Unbilled", "0-30d", "31-60d", "61-90d", "90+d"])
    for c in ws[2]:
        c.font = Font(bold=True)
    for r in rep["customers"]:
        ws.append([r["customer_name"], r["type"], r["phone"], r["credit_limit"], r["outstanding"],
                   r["overdue"], r["unbilled"], r["b0_30"], r["b31_60"], r["b61_90"], r["b90_plus"]])
    for col in ws.columns:
        ws.column_dimensions[col[0].column_letter].width = 16
    buf = io.BytesIO(); wb.save(buf)
    return buf.getvalue()


def _outstanding_pdf(rep: dict) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=landscape(A4), leftMargin=24, rightMargin=24, topMargin=24, bottomMargin=24)
    st = getSampleStyleSheet()
    tstyle = TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1f3a4d")),
                         ("TEXTCOLOR", (0, 0), (-1, 0), colors.white), ("FONTSIZE", (0, 0), (-1, -1), 8),
                         ("GRID", (0, 0), (-1, -1), 0.25, colors.grey)])
    t = rep["totals"]
    el = [
        Paragraph(f"Outstanding & Ageing Report - {rep['site']} ({rep['date']})", st["Title"]),
        Paragraph(f"Total Outstanding: INR {t['outstanding']:.2f} | Overdue: INR {t['overdue']:.2f} | Unbilled: INR {t['unbilled']:.2f}", st["Normal"]),
        Spacer(1, 8),
    ]
    rows = [["Customer", "Type", "Limit", "Outstanding", "Overdue", "Unbilled", "0-30d", "31-60d", "61-90d", "90+d"]]
    for r in rep["customers"]:
        rows.append([r["customer_name"][:24], r["type"], f"{r['credit_limit']:.0f}", f"{r['outstanding']:.2f}",
                     f"{r['overdue']:.2f}", f"{r['unbilled']:.2f}", f"{r['b0_30']:.2f}",
                     f"{r['b31_60']:.2f}", f"{r['b61_90']:.2f}", f"{r['b90_plus']:.2f}"])
    el.append(Table(rows, style=tstyle, repeatRows=1))
    doc.build(el)
    return buf.getvalue()


@router.get("/customer-ledger")
def customer_ledger_report(customer_id: str, date_from: Optional[date] = None, date_to: Optional[date] = None,
                           format: str = Query("json", pattern="^(json|xlsx|pdf)$"),
                           ctx: Ctx = Depends(require("report.view", "billing.read"))):
    rep = _customer_ledger_json(customer_id, date_from, date_to, ctx)
    if format == "xlsx":
        from openpyxl import Workbook
        from openpyxl.styles import Font
        wb = Workbook()
        ws = wb.active
        ws.title = "Customer Ledger"
        ws.append([f"Customer Ledger - {rep['customer']['name']}"]); ws["A1"].font = Font(bold=True, size=13)
        ws.append(["Closing Balance", rep["closing_balance"], "Unbilled Dispatch", rep["exposure"]["unbilled_amount"]])
        ws.append([])
        ws.append(["Date", "Type", "Ref No", "Description", "Debit", "Credit", "Balance"])
        for c in ws[4]:
            c.font = Font(bold=True)
        for e in rep["entries"]:
            ws.append([e["date"], e["type"], e["ref_no"], e["description"], e["debit"], e["credit"], e["balance"]])
        for col in ws.columns:
            ws.column_dimensions[col[0].column_letter].width = 18
        buf = io.BytesIO(); wb.save(buf)
        return Response(buf.getvalue(),
                        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": f'attachment; filename="ledger-{rep["customer"]["name"]}.xlsx"'})
    if format == "pdf":
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.styles import getSampleStyleSheet
        from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
        buf = io.BytesIO()
        doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=24, rightMargin=24, topMargin=24, bottomMargin=24)
        st = getSampleStyleSheet()
        tstyle = TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1f3a4d")),
                             ("TEXTCOLOR", (0, 0), (-1, 0), colors.white), ("FONTSIZE", (0, 0), (-1, -1), 8),
                             ("GRID", (0, 0), (-1, -1), 0.25, colors.grey)])
        el = [
            Paragraph(f"Customer Ledger - {rep['customer']['name']}", st["Title"]),
            Paragraph(f"Closing Balance: INR {rep['closing_balance']:.2f} | Unbilled: INR {rep['exposure']['unbilled_amount']:.2f}", st["Normal"]),
            Spacer(1, 8),
        ]
        rows = [["Date", "Type", "Ref No", "Description", "Debit", "Credit", "Balance"]]
        for e in rep["entries"]:
            rows.append([e["date"], e["type"], e["ref_no"], e["description"][:28],
                         f"{e['debit']:.2f}", f"{e['credit']:.2f}", f"{e['balance']:.2f}"])
        el.append(Table(rows, style=tstyle, repeatRows=1))
        doc.build(el)
        return Response(buf.getvalue(), media_type="application/pdf",
                        headers={"Content-Disposition": f'attachment; filename="ledger-{rep["customer"]["name"]}.pdf"'})
    return rep


@router.get("/sales")
def sales_report(date_from: Optional[date] = None, date_to: Optional[date] = None,
                 format: str = Query("json", pattern="^(json|xlsx)$"),
                 ctx: Ctx = Depends(require("report.view", "billing.read"))):
    d1 = date_from or local_today(ctx).replace(day=1)
    d2 = date_to or local_today(ctx)
    invs = ctx.db.execute(
        select(Invoice).where(
            Invoice.tenant_id == ctx.tenant_id, Invoice.site_id == ctx.site_id,
            Invoice.status != "cancelled", Invoice.invoice_date >= d1, Invoice.invoice_date <= d2,
        ).order_by(Invoice.invoice_date, Invoice.invoice_seq)
    ).scalars().all()
    items = ctx.db.execute(
        select(InvoiceItem)
        .join(Invoice, Invoice.id == InvoiceItem.invoice_id)
        .where(
            Invoice.tenant_id == ctx.tenant_id, Invoice.site_id == ctx.site_id,
            Invoice.status != "cancelled", Invoice.invoice_date >= d1, Invoice.invoice_date <= d2,
        )
    ).scalars().all()
    by_mat = defaultdict(lambda: {"tonnes": 0.0, "taxable": 0.0, "total": 0.0})
    for it in items:
        by_mat[it.material_name]["tonnes"] += float(it.qty_tonnes)
        by_mat[it.material_name]["taxable"] += float(it.taxable_amount)
        by_mat[it.material_name]["total"] += float(it.line_total)
    rep = {
        "date_from": d1.isoformat(), "date_to": d2.isoformat(), "site": site_of(ctx).name,
        "totals": {
            "count": len(invs),
            "subtotal": round(sum(float(i.subtotal) for i in invs), 2),
            "cgst": round(sum(float(i.cgst_total) for i in invs), 2),
            "sgst": round(sum(float(i.sgst_total) for i in invs), 2),
            "igst": round(sum(float(i.igst_total) for i in invs), 2),
            "grand_total": round(sum(float(i.grand_total) for i in invs), 2),
            "collected": round(sum(float(i.paid_amount) for i in invs), 2),
            "balance": round(sum(float(i.balance_amount) for i in invs), 2),
        },
        "by_material": [
            {"material": k, "tonnes": round(v["tonnes"], 3),
             "taxable": round(v["taxable"], 2), "total": round(v["total"], 2)}
            for k, v in sorted(by_mat.items())
        ],
        "invoices": [
            {"invoice_no": i.invoice_no, "date": i.invoice_date.isoformat(), "customer": i.customer_name,
             "subtotal": float(i.subtotal), "tax": round(float(i.cgst_total) + float(i.sgst_total) + float(i.igst_total), 2),
             "grand_total": float(i.grand_total), "paid": float(i.paid_amount), "balance": float(i.balance_amount),
             "status": i.status}
            for i in invs
        ],
    }
    if format == "xlsx":
        from openpyxl import Workbook
        from openpyxl.styles import Font
        wb = Workbook()
        ws = wb.active; ws.title = "Sales Register"
        ws.append([f"Sales Register - {rep['site']} ({d1} to {d2})"]); ws["A1"].font = Font(bold=True, size=13)
        ws.append(["Invoice No", "Date", "Customer", "Subtotal", "Tax", "Grand Total", "Paid", "Balance", "Status"])
        for c in ws[2]:
            c.font = Font(bold=True)
        for r in rep["invoices"]:
            ws.append([r["invoice_no"], r["date"], r["customer"], r["subtotal"], r["tax"],
                       r["grand_total"], r["paid"], r["balance"], r["status"]])
        for col in ws.columns:
            ws.column_dimensions[col[0].column_letter].width = 18
        buf = io.BytesIO(); wb.save(buf)
        return Response(buf.getvalue(),
                        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": f'attachment; filename="sales-{d1}-{d2}.xlsx"'})
    return rep


@dashboard_router.get("/dashboard/owner")
def owner_dashboard(on: Optional[date] = None, ctx: Ctx = Depends(require("report.view", "billing.read"))):
    """Real-time Owner Mobile/Web dashboard KPIs."""
    d = on or local_today(ctx)
    lo, hi = day_bounds(ctx, d)
    done_w = ctx.db.execute(
        select(Weighment).where(
            Weighment.tenant_id == ctx.tenant_id, Weighment.site_id == ctx.site_id,
            Weighment.status == "completed", Weighment.created_at >= lo, Weighment.created_at < hi,
        )
    ).scalars().all()
    ser_w = serialize(ctx, done_w)
    by_mat = defaultdict(lambda: {"trips": 0, "tonnes": 0.0, "amount": 0.0})
    for r in ser_w:
        k = r["material"] or "-"
        by_mat[k]["trips"] += 1
        by_mat[k]["tonnes"] = round(by_mat[k]["tonnes"] + (r["net_weight"] or 0) / 1000.0, 3)
        by_mat[k]["amount"] = round(by_mat[k]["amount"] + float(r.get("estimated_amount") or 0), 2)

    today_invs = ctx.db.execute(
        select(Invoice).where(
            Invoice.tenant_id == ctx.tenant_id, Invoice.site_id == ctx.site_id,
            Invoice.status != "cancelled", Invoice.invoice_date == d,
        )
    ).scalars().all()
    today_pays = ctx.db.execute(
        select(Payment).where(
            Payment.tenant_id == ctx.tenant_id, Payment.site_id == ctx.site_id,
            Payment.status == "posted", Payment.payment_date == d,
        )
    ).scalars().all()
    pay_modes = defaultdict(float)
    for p in today_pays:
        pay_modes[p.mode] = round(pay_modes[p.mode] + float(p.amount), 2)

    out_rep = outstanding_report("json", ctx)
    top_debtors = sorted(out_rep["customers"], key=lambda x: x["outstanding"], reverse=True)[:5]
    today_alerts = alerts(d, d, ctx)

    # 7-day trend
    trend = []
    for delta in range(6, -1, -1):
        td = d - timedelta(days=delta)
        tlo, thi = day_bounds(ctx, td)
        kg = ctx.db.scalar(
            select(func.coalesce(func.sum(Weighment.net_weight), 0)).where(
                Weighment.tenant_id == ctx.tenant_id, Weighment.site_id == ctx.site_id,
                Weighment.status == "completed", Weighment.created_at >= tlo, Weighment.created_at < thi,
            )
        ) or 0
        sales_amt = ctx.db.scalar(
            select(func.coalesce(func.sum(Invoice.grand_total), 0)).where(
                Invoice.tenant_id == ctx.tenant_id, Invoice.site_id == ctx.site_id,
                Invoice.status != "cancelled", Invoice.invoice_date == td,
            )
        ) or 0
        trend.append({"date": td.isoformat(), "tonnes": round(kg / 1000.0, 3), "billed": round(float(sales_amt), 2)})

    # Phase 3 KPIs: today's production, stock levels, fuel
    prods = ctx.db.execute(select(ProductionEntry).where(
        ProductionEntry.tenant_id == ctx.tenant_id, ProductionEntry.site_id == ctx.site_id,
        ProductionEntry.status == "posted", ProductionEntry.prod_date == d,
    )).scalars().all()
    eb_units = float(ctx.db.scalar(select(func.coalesce(func.sum(ElectricityReading.units_consumed), 0)).where(
        ElectricityReading.tenant_id == ctx.tenant_id, ElectricityReading.site_id == ctx.site_id,
        ElectricityReading.reading_date == d,
    )) or 0)
    prod_t = round(sum(float(p.total_output_tonnes) for p in prods), 3)
    fed_t = round(sum(float(p.raw_material_fed_tonnes) for p in prods), 3)
    stock_rows = stock_service.stock_summary_rows(ctx.db, ctx.tenant_id, ctx.site_id)
    fuel_today = ctx.db.execute(select(FuelIssue).where(
        FuelIssue.tenant_id == ctx.tenant_id, FuelIssue.site_id == ctx.site_id,
        FuelIssue.status == "posted", FuelIssue.issue_date == d,
    )).scalars().all()
    tanks = ctx.db.execute(select(FuelTank).where(
        FuelTank.tenant_id == ctx.tenant_id, FuelTank.site_id == ctx.site_id, FuelTank.status == "active"
    )).scalars().all()

    return {
        "date": d.isoformat(),
        "site": site_of(ctx).name,
        "dispatch": {
            "trips": len(done_w),
            "tonnes": round(sum((w.net_weight or 0) for w in done_w) / 1000.0, 3),
            "estimated_value": round(sum(float(w.estimated_amount or 0) for w in done_w), 2),
            "by_material": [{"material": k, **v} for k, v in sorted(by_mat.items())],
        },
        "billing": {
            "invoices_count": len(today_invs),
            "billed_today": round(sum(float(i.grand_total) for i in today_invs), 2),
            "collected_today": round(sum(float(p.amount) for p in today_pays), 2),
            "collections_by_mode": dict(pay_modes),
        },
        "receivables": {
            "total_outstanding": out_rep["totals"]["outstanding"],
            "total_overdue": out_rep["totals"]["overdue"],
            "unbilled_dispatch": out_rep["totals"]["unbilled"],
            "top_debtors": top_debtors,
        },
        "production": {
            "entries": len(prods),
            "raw_fed_tonnes": fed_t,
            "produced_tonnes": prod_t,
            "yield_pct": round((prod_t / fed_t) * 100.0, 2) if fed_t > 0 else 0.0,
            "electricity_units": round(eb_units, 2),
            "units_per_tonne": round(eb_units / prod_t, 2) if prod_t > 0 else None,
        },
        "stock": {
            "total_tonnes": round(sum(r["balance_tonnes"] for r in stock_rows), 3),
            "items": stock_rows[:12],
        },
        "fuel": {
            "issued_today_litres": round(sum(float(f.litres) for f in fuel_today), 2),
            "abnormal_today": sum(1 for f in fuel_today if f.is_abnormal),
            "tank_stock_litres": round(sum(float(t.current_stock_litres) for t in tanks), 2),
        },
        "alerts_count": len(today_alerts),
        "alerts": today_alerts[:10],
        "trend_7d": trend,
    }


@router.get("/profit")
def profit_report(date_from: Optional[date] = None, date_to: Optional[date] = None,
                  format: str = Query("json", pattern="^(json|xlsx)$"),
                  ctx: Ctx = Depends(require("accounts.read", "report.view"))):
    """Real Profit per Tonne: dispatch/sales revenue minus fuel, spares, maintenance, labour, royalty, and expenses."""
    d1 = date_from or local_today(ctx).replace(day=1)
    d2 = date_to or local_today(ctx)
    lo, hi = day_bounds(ctx, d1)[0], day_bounds(ctx, d2)[1]

    ws = ctx.db.execute(select(Weighment).where(
        Weighment.tenant_id == ctx.tenant_id, Weighment.site_id == ctx.site_id,
        Weighment.status == "completed", Weighment.created_at >= lo, Weighment.created_at < hi,
    )).scalars().all()
    tonnes = round(sum((w.net_weight or 0) for w in ws) / 1000.0, 3)
    dispatch_rev = round(sum(float(w.estimated_amount or 0) for w in ws), 2)
    royalty_cost = round(sum(float(w.royalty_amount or 0) for w in ws), 2)

    fuel_cost = float(ctx.db.scalar(select(func.coalesce(func.sum(FuelPurchase.total_amount), 0)).where(
        FuelPurchase.tenant_id == ctx.tenant_id, FuelPurchase.site_id == ctx.site_id,
        FuelPurchase.status == "posted", FuelPurchase.purchase_date >= d1, FuelPurchase.purchase_date <= d2,
    )) or 0)
    maint_cost = float(ctx.db.scalar(select(func.coalesce(func.sum(MaintenanceTicket.total_cost), 0)).where(
        MaintenanceTicket.tenant_id == ctx.tenant_id, MaintenanceTicket.site_id == ctx.site_id,
        MaintenanceTicket.issue_date >= d1, MaintenanceTicket.issue_date <= d2,
    )) or 0)
    labour_cost = float(ctx.db.scalar(select(func.coalesce(func.sum(Payslip.net_pay), 0)).where(
        Payslip.tenant_id == ctx.tenant_id, Payslip.site_id == ctx.site_id,
        Payslip.status != "cancelled", Payslip.period_month >= d1.strftime("%Y-%m"),
        Payslip.period_month <= d2.strftime("%Y-%m"),
    )) or 0)
    other_exp = float(ctx.db.scalar(select(func.coalesce(func.sum(Expense.amount), 0)).where(
        Expense.tenant_id == ctx.tenant_id, Expense.site_id == ctx.site_id,
        Expense.status == "posted", Expense.exp_date >= d1, Expense.exp_date <= d2,
    )) or 0)

    total_cost = round(fuel_cost + maint_cost + labour_cost + royalty_cost + other_exp, 2)
    net_profit = round(dispatch_rev - total_cost, 2)
    rep = {
        "date_from": d1.isoformat(), "date_to": d2.isoformat(), "site": site_of(ctx).name,
        "tonnes_dispatched": tonnes,
        "revenue": dispatch_rev,
        "costs": {
            "fuel": round(fuel_cost, 2),
            "maintenance_spares": round(maint_cost, 2),
            "labour": round(labour_cost, 2),
            "royalty": royalty_cost,
            "other_expenses": round(other_exp, 2),
            "total": total_cost,
        },
        "net_profit": net_profit,
        "revenue_per_tonne": round(dispatch_rev / tonnes, 2) if tonnes > 0 else 0.0,
        "cost_per_tonne": round(total_cost / tonnes, 2) if tonnes > 0 else 0.0,
        "profit_per_tonne": round(net_profit / tonnes, 2) if tonnes > 0 else 0.0,
    }
    if format == "xlsx":
        from openpyxl import Workbook
        from openpyxl.styles import Font
        wb = Workbook(); ws_x = wb.active; ws_x.title = "Profit per Tonne"
        ws_x.append([f"Profit & Cost per Tonne - {rep['site']} ({d1} to {d2})"]); ws_x["A1"].font = Font(bold=True, size=13)
        for k, v in (
            ("Tonnes Dispatched", tonnes), ("Revenue (₹)", dispatch_rev),
            ("Fuel Cost (₹)", rep["costs"]["fuel"]), ("Maintenance & Spares (₹)", rep["costs"]["maintenance_spares"]),
            ("Labour (₹)", rep["costs"]["labour"]), ("Royalty (₹)", royalty_cost),
            ("Other Expenses (₹)", rep["costs"]["other_expenses"]), ("Total Cost (₹)", total_cost),
            ("Net Profit (₹)", net_profit), ("Profit / Tonne (₹/t)", rep["profit_per_tonne"]),
        ):
            ws_x.append([k, v])
        ws_x.column_dimensions["A"].width = 28; ws_x.column_dimensions["B"].width = 18
        buf = io.BytesIO(); wb.save(buf)
        return Response(buf.getvalue(),
                        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": f'attachment; filename="profit-{d1}-{d2}.xlsx"'})
    return rep
