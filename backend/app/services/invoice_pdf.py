"""GST Invoice, Quotation, and Payment Receipt rendering (HTML + ReportLab PDF)."""
import html
import io

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from .ticket import qr_data_uri

_ONES = [
    "", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine",
    "Ten", "Eleven", "Twelve", "Thirteen", "Fourteen", "Fifteen", "Sixteen",
    "Seventeen", "Eighteen", "Nineteen",
]
_TENS = ["", "", "Twenty", "Thirty", "Forty", "Fifty", "Sixty", "Seventy", "Eighty", "Ninety"]


def _two(n: int) -> str:
    if n < 20:
        return _ONES[n]
    return _TENS[n // 10] + (f" {_ONES[n % 10]}" if n % 10 else "")


def _int_words_indian(n: int) -> str:
    if n == 0:
        return "Zero"
    parts = []
    crore, n = divmod(n, 10_000_000)
    lakh, n = divmod(n, 100_000)
    thousand, n = divmod(n, 1_000)
    hundred, rem = divmod(n, 100)
    if crore:
        parts.append(f"{_int_words_indian(crore)} Crore")
    if lakh:
        parts.append(f"{_two(lakh)} Lakh")
    if thousand:
        parts.append(f"{_two(thousand)} Thousand")
    if hundred:
        parts.append(f"{_ONES[hundred]} Hundred")
    if rem:
        parts.append(_two(rem))
    return " ".join(parts)


def rupees_in_words(amount: float) -> str:
    whole = int(round(amount))
    return f"INR {_int_words_indian(abs(whole))} Only"


def render_invoice_html(inv: dict, tenant_name: str, company_gstin: str, company_address: str, site_name: str) -> str:
    e = html.escape
    qr_block = ""
    if inv.get("einvoice_qr"):
        qr_block = f'<div style="text-align:right"><img src="{qr_data_uri(inv["einvoice_qr"])}" width="96"><div class="mut">e-Invoice QR</div></div>'
    rows_html = "".join(
        f"<tr><td>{i}</td><td>{e(it['material_name'])}</td><td>{e(it.get('hsn_code') or '-')}</td>"
        f"<td class='n'>{it['qty_tonnes']:.3f}</td><td class='n'>{it['rate']:.2f}</td>"
        f"<td class='n'>{it['taxable_amount']:.2f}</td>"
        f"<td class='n'>{it['cgst_amount']:.2f}</td><td class='n'>{it['sgst_amount']:.2f}</td>"
        f"<td class='n'>{it['igst_amount']:.2f}</td><td class='n'><b>{it['line_total']:.2f}</b></td></tr>"
        for i, it in enumerate(inv.get("items", []), 1)
    )
    cancelled = "<div class='banner'>CANCELLED INVOICE</div>" if inv["status"] == "cancelled" else ""
    eway = f" | E-Way Bill: <b>{e(inv['eway_bill_no'])}</b>" if inv.get("eway_bill_no") else ""
    irn = f"<div>IRN: <code>{e(inv['irn'])}</code> (Ack: {e(inv.get('ack_no') or '-')})</div>" if inv.get("irn") else ""
    return f"""<!doctype html><meta charset=utf-8><title>{e(inv['invoice_no'])}</title>
<style>body{{font:13px/1.4 system-ui,sans-serif;max-width:820px;margin:16px auto;color:#111}}
.hdr{{display:flex;justify-content:space-between;border-bottom:2px solid #1f3a4d;padding-bottom:8px;margin-bottom:10px}}
.mut{{color:#555;font-size:12px}}table{{width:100%;border-collapse:collapse;margin:10px 0}}
th,td{{border:1px solid #cbd5e1;padding:6px 8px;text-align:left}}th{{background:#1f3a4d;color:#fff}}
.n{{text-align:right;font-variant-numeric:tabular-nums}}.banner{{text-align:center;font-weight:700;color:#b91c1c;border:2px solid #b91c1c;padding:4px;margin-bottom:8px}}
@media print{{body{{margin:0}}button{{display:none}}}}</style>
<div style="text-align:right"><button onclick="window.print()">Print</button></div>
{cancelled}
<div class=hdr><div><h2 style="margin:0">{e(tenant_name)}</h2><div>{e(site_name)} — {e(company_address)}</div>
<div>GSTIN: <b>{e(company_gstin)}</b></div></div>{qr_block}</div>
<h3 style="margin:4px 0">TAX INVOICE</h3>
<div style="display:flex;justify-content:space-between;gap:12px;margin-bottom:8px">
<div><b>Bill To:</b> {e(inv['customer_name'])}<br>GSTIN: {e(inv.get('customer_gstin') or 'Unregistered')}<br>Place of Supply: {e(inv['place_of_supply'])}</div>
<div style="text-align:right">Invoice No: <b>{e(inv['invoice_no'])}</b><br>Date: {e(str(inv['invoice_date']))} | Due: {e(str(inv['due_date']))}<br>Status: <b>{e(inv['status'].upper())}</b>{eway}</div>
</div>{irn}
<table><tr><th>#</th><th>Material</th><th>HSN</th><th class=n>Qty (t)</th><th class=n>Rate</th><th class=n>Taxable</th><th class=n>CGST</th><th class=n>SGST</th><th class=n>IGST</th><th class=n>Total</th></tr>
{rows_html}</table>
<table style="width:320px;margin-left:auto">
<tr><td>Subtotal</td><td class=n>₹ {inv['subtotal']:.2f}</td></tr>
<tr><td>CGST</td><td class=n>₹ {inv['cgst_total']:.2f}</td></tr>
<tr><td>SGST</td><td class=n>₹ {inv['sgst_total']:.2f}</td></tr>
<tr><td>IGST</td><td class=n>₹ {inv['igst_total']:.2f}</td></tr>
<tr><td>Round Off</td><td class=n>₹ {inv['round_off']:.2f}</td></tr>
<tr><th>Grand Total</th><th class=n>₹ {inv['grand_total']:.2f}</th></tr>
<tr><td>Paid</td><td class=n>₹ {inv['paid_amount']:.2f}</td></tr>
<tr><td><b>Balance</b></td><td class=n><b>₹ {inv['balance_amount']:.2f}</b></td></tr>
</table>
<div><b>Amount in words:</b> {e(rupees_in_words(inv['grand_total']))}</div>"""


def render_invoice_pdf(inv: dict, tenant_name: str, company_gstin: str, company_address: str, site_name: str) -> bytes:
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=28, rightMargin=28, topMargin=28, bottomMargin=28)
    st = getSampleStyleSheet()
    tstyle = TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1f3a4d")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTSIZE", (0, 0), (-1, -1), 8.5),
        ("GRID", (0, 0), (-1, -1), 0.3, colors.grey),
        ("ALIGN", (3, 1), (-1, -1), "RIGHT"),
    ])
    el = [
        Paragraph(f"<b>{html.escape(tenant_name)}</b> ({html.escape(site_name)})", st["Title"]),
        Paragraph(f"GSTIN: {html.escape(company_gstin)} | {html.escape(company_address)}", st["Normal"]),
        Spacer(1, 6),
        Paragraph(f"<b>TAX INVOICE: {html.escape(inv['invoice_no'])}</b> &nbsp;&nbsp; Date: {inv['invoice_date']} &nbsp;&nbsp; Due: {inv['due_date']}", st["Heading3"]),
        Paragraph(f"Customer: <b>{html.escape(inv['customer_name'])}</b> | GSTIN: {html.escape(inv.get('customer_gstin') or 'Unregistered')} | POS: {html.escape(inv['place_of_supply'])}", st["Normal"]),
    ]
    if inv.get("irn"):
        el.append(Paragraph(f"IRN: {html.escape(inv['irn'])} | Ack: {html.escape(inv.get('ack_no') or '-')}", st["Normal"]))
    if inv.get("eway_bill_no"):
        el.append(Paragraph(f"E-Way Bill: {html.escape(inv['eway_bill_no'])}", st["Normal"]))
    el.append(Spacer(1, 8))
    rows = [["#", "Material", "HSN", "Qty(t)", "Rate", "Taxable", "CGST", "SGST", "IGST", "Total"]]
    for i, it in enumerate(inv.get("items", []), 1):
        rows.append([
            i, it["material_name"], it.get("hsn_code") or "-", f"{it['qty_tonnes']:.3f}",
            f"{it['rate']:.2f}", f"{it['taxable_amount']:.2f}", f"{it['cgst_amount']:.2f}",
            f"{it['sgst_amount']:.2f}", f"{it['igst_amount']:.2f}", f"{it['line_total']:.2f}",
        ])
    el += [Table(rows, style=tstyle, repeatRows=1), Spacer(1, 10)]
    tot = [
        ["Subtotal", f"INR {inv['subtotal']:.2f}"],
        ["CGST + SGST + IGST", f"INR {inv['cgst_total'] + inv['sgst_total'] + inv['igst_total']:.2f}"],
        ["Round Off", f"INR {inv['round_off']:.2f}"],
        ["Grand Total", f"INR {inv['grand_total']:.2f}"],
        ["Paid / Balance", f"INR {inv['paid_amount']:.2f} / INR {inv['balance_amount']:.2f}"],
    ]
    el.append(Table(tot, style=TableStyle([("GRID", (0, 0), (-1, -1), 0.3, colors.grey), ("ALIGN", (1, 0), (1, -1), "RIGHT")]), hAlign="RIGHT"))
    el.append(Spacer(1, 8))
    el.append(Paragraph(f"Amount in words: {html.escape(rupees_in_words(inv['grand_total']))}", st["Normal"]))
    doc.build(el)
    return buf.getvalue()


def render_receipt_html(pay: dict, customer_name: str, tenant_name: str, site_name: str) -> str:
    e = html.escape
    return f"""<!doctype html><meta charset=utf-8><title>{e(pay['receipt_no'])}</title>
<style>body{{font:13px/1.4 system-ui,sans-serif;max-width:540px;margin:16px auto;border:1px solid #cbd5e1;padding:16px}}
table{{width:100%;border-collapse:collapse;margin-top:8px}}td{{padding:5px;border-bottom:1px solid #eee}}.n{{text-align:right}}</style>
<h2 style="margin:0">{e(tenant_name)}</h2><div>{e(site_name)}</div><hr>
<h3>PAYMENT RECEIPT: {e(pay['receipt_no'])}</h3>
<table>
<tr><td>Date</td><td><b>{e(str(pay['payment_date']))}</b></td></tr>
<tr><td>Customer</td><td><b>{e(customer_name)}</b></td></tr>
<tr><td>Mode</td><td>{e(pay['mode'].upper())}</td></tr>
<tr><td>Reference</td><td>{e(pay.get('reference') or '-')}</td></tr>
<tr><td>Amount Received</td><td class=n><b>₹ {pay['amount']:.2f}</b></td></tr>
<tr><td>Allocated</td><td class=n>₹ {pay['allocated_amount']:.2f}</td></tr>
<tr><td>Unallocated</td><td class=n>₹ {pay['unallocated_amount']:.2f}</td></tr>
<tr><td>Status</td><td>{e(pay['status'].upper())}</td></tr>
</table>
<p><b>In words:</b> {e(rupees_in_words(pay['amount']))}</p>"""
