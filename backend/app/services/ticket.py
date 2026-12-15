"""Ticket rendering: 80mm thermal HTML (with QR) and fixed-width text for dot-matrix."""
import base64
import html
import io

import qrcode

from ..config import settings
from ..security import ticket_signature


def verify_url(ticket_id: str) -> str:
    return f"{settings.public_base_url}/verify/{ticket_id}?sig={ticket_signature(ticket_id)}"


def qr_data_uri(text: str) -> str:
    buf = io.BytesIO()
    qrcode.make(text, box_size=4, border=1).save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


def _fmt(dt):
    return dt.strftime("%d-%m-%Y %H:%M") if dt else "-"


def _tonnes(kg):
    return f"{kg / 1000:.3f} t" if kg is not None else "-"


def rows(d: dict):
    return [
        ("Ticket No", d["ticket_no"]), ("Vehicle", d["vehicle_no"]), ("Driver", d["driver"]),
        ("Customer", d["customer"]), ("Material", d["material"]), ("Destination", d["destination"]),
        ("Gross", f'{d["gross_weight"]} kg  {_fmt(d["gross_time"])}'),
        ("Tare", f'{d["tare_weight"]} kg  {_fmt(d["tare_time"])}'),
        ("NET", f'{d["net_weight"]} kg ({_tonnes(d["net_weight"])})'),
        ("Operator", d["operator"]),
    ]


def render_html(d: dict, header: list[str], copy_no: int) -> str:
    e = html.escape
    head = "".join(f"<div>{e(h)}</div>" for h in header)
    body = "".join(f"<tr><td>{e(k)}</td><td><b>{e(str(v))}</b></td></tr>" for k, v in rows(d))
    flag = "<div class='m'>MANUAL WEIGHT</div>" if d["weight_source"] == "manual" else ""
    dup = f"<div class='m'>DUPLICATE COPY #{copy_no}</div>" if copy_no > 1 else ""
    return f"""<!doctype html><meta charset=utf-8><title>{e(d['ticket_no'])}</title>
<style>@page{{size:80mm auto;margin:2mm}}body{{width:76mm;font:12px monospace;margin:0}}
.h{{text-align:center;font-weight:bold}}table{{width:100%;border-collapse:collapse}}td{{padding:1px 0;vertical-align:top}}
.m{{text-align:center;font-weight:bold;border:1px solid #000;margin:3px 0}}.c{{text-align:center}}</style>
<div class=h>{head}</div><hr>{flag}{dup}<table>{body}</table><hr>
<div class=c><img src="{qr_data_uri(verify_url(d['id']))}" width=110><div>Scan to verify</div>
<div>{e(_fmt(d['completed_at']))}</div></div>"""


def render_text(d: dict, header: list[str], copy_no: int, width: int = 40) -> str:
    out = [h.center(width) for h in header] + ["-" * width]
    if d["weight_source"] == "manual":
        out.append("*** MANUAL WEIGHT ***".center(width))
    if copy_no > 1:
        out.append(f"*** DUPLICATE COPY #{copy_no} ***".center(width))
    for k, v in rows(d):
        out.append(f"{k:<11}: {v}"[:width])
    out += ["-" * width, f"Verify: {d['ticket_no']}", ""]
    return "\n".join(out)
