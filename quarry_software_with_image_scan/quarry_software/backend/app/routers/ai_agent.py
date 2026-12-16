"""Free, offline-capable Tamil & English Quarry AI Assistant (zero external API keys)."""
import re
from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import func, select

from ..deps import Ctx, require
from ..models import AuditLog, Customer, FuelIssue, FuelTank, Invoice, Payment, User, Weighment
from ..services import stock_service
from .reports import alerts as get_alerts, outstanding_report, profit_report
from .weighbridge import day_bounds, local_today

router = APIRouter(tags=["ai-assistant"])


class ChatIn(BaseModel):
    message: str
    lang: str = "ta"


@router.post("/ai/chat")
def ai_chat(body: ChatIn, ctx: Ctx = Depends(require("weighment.read", "report.view", "billing.read"))):
    q = body.message.strip().lower()
    today = local_today(ctx)
    lo, hi = day_bounds(ctx, today)
    ta = body.lang == "ta" or bool(re.search(r"[\u0B80-\u0BFF]", body.message))

    # 1. Today's dispatch / sales / trips
    if any(k in q for k in ("இன்று", "இன்றைய", "விற்பனை", "லோடு", "டன்", "dispatch", "today", "sales", "trips", "tonnes", "innaiku", "evlo")):
        ws = ctx.db.execute(select(Weighment).where(
            Weighment.tenant_id == ctx.tenant_id, Weighment.site_id == ctx.site_id,
            Weighment.status == "completed", Weighment.created_at >= lo, Weighment.created_at < hi,
        )).scalars().all()
        trips = len(ws)
        tonnes = round(sum((w.net_weight or 0) for w in ws) / 1000.0, 3)
        billed = float(ctx.db.scalar(select(func.coalesce(func.sum(Invoice.grand_total), 0)).where(
            Invoice.tenant_id == ctx.tenant_id, Invoice.site_id == ctx.site_id,
            Invoice.status != "cancelled", Invoice.invoice_date == today,
        )) or 0)
        collected = float(ctx.db.scalar(select(func.coalesce(func.sum(Payment.amount), 0)).where(
            Payment.tenant_id == ctx.tenant_id, Payment.site_id == ctx.site_id,
            Payment.status == "posted", Payment.payment_date == today,
        )) or 0)
        if ta:
            reply = (f"இன்று ({today}) மொத்தம் {trips} லோடுகள், {tonnes:.2f} டன் அனுப்பப்பட்டுள்ளது. "
                     f"இன்றைய பில் ₹{billed:,.0f}, வசூல் ₹{collected:,.0f}.")
        else:
            reply = (f"Today ({today}): {trips} trips, {tonnes:.2f} tonnes dispatched. "
                     f"Billed ₹{billed:,.0f}, Collected ₹{collected:,.0f}.")
        return {"reply": reply, "lang": "ta" if ta else "en"}

    # 2. Outstanding / receivables / balance
    if any(k in q for k in ("பாக்கி", "நிலுவை", "கடன்", "outstanding", "receivable", "balance", "due", "bakki")):
        out = outstanding_report("json", ctx)
        tot = out["totals"]["outstanding"]
        ov = out["totals"]["overdue"]
        top = out["customers"][0]["customer_name"] if out["customers"] else "-"
        if ta:
            reply = f"மொத்த வரவேண்டிய பாக்கி ₹{tot:,.0f} (காலாவதியானது ₹{ov:,.0f}). அதிக பாக்கி உள்ளவர்: {top}."
        else:
            reply = f"Total outstanding is ₹{tot:,.0f} (Overdue: ₹{ov:,.0f}). Top debtor: {top}."
        return {"reply": reply, "lang": "ta" if ta else "en"}

    # 3. Stock
    if any(k in q for k in ("ஸ்டாக்", "இருப்பு", "stock", "yard", "iruppu")):
        rows = stock_service.stock_summary_rows(ctx.db, ctx.tenant_id, ctx.site_id)
        tot = round(sum(r["balance_tonnes"] for r in rows), 2)
        top3 = ", ".join(f"{r['material_code']}: {r['balance_tonnes']:.1f}t" for r in rows[:4])
        if ta:
            reply = f"மொத்த ஸ்டாக் இருப்பு {tot:.1f} டன். ({top3})"
        else:
            reply = f"Total stock is {tot:.1f} tonnes. ({top3})"
        return {"reply": reply, "lang": "ta" if ta else "en"}

    # 4. Fuel / Diesel
    if any(k in q for k in ("டீசல்", "எரிபொருள்", "fuel", "diesel", "tank")):
        tanks = ctx.db.execute(select(FuelTank).where(
            FuelTank.tenant_id == ctx.tenant_id, FuelTank.site_id == ctx.site_id, FuelTank.status == "active"
        )).scalars().all()
        stk = round(sum(float(t.current_stock_litres) for t in tanks), 1)
        issued = float(ctx.db.scalar(select(func.coalesce(func.sum(FuelIssue.litres), 0)).where(
            FuelIssue.tenant_id == ctx.tenant_id, FuelIssue.site_id == ctx.site_id,
            FuelIssue.status == "posted", FuelIssue.issue_date == today,
        )) or 0)
        if ta:
            reply = f"டீசல் டேங்க் இருப்பு {stk} லிட்டர். இன்று வழங்கப்பட்டது {issued:.1f} லிட்டர்."
        else:
            reply = f"Diesel tank stock is {stk} L. Issued today: {issued:.1f} L."
        return {"reply": reply, "lang": "ta" if ta else "en"}

    # 5. Profit
    if any(k in q for k in ("லாபம்", "செலவு", "profit", "cost", "margin", "labam")):
        p = profit_report(None, None, "json", ctx)
        if ta:
            reply = (f"இந்த மாதம் {p['tonnes_dispatched']:.1f} டன் அனுப்பப்பட்டு, "
                     f"நிகர லாபம் ₹{p['net_profit']:,.0f} (டன்னுக்கு ₹{p['profit_per_tonne']:,.0f}).")
        else:
            reply = (f"This month: {p['tonnes_dispatched']:.1f} t dispatched, "
                     f"Net Profit ₹{p['net_profit']:,.0f} (₹{p['profit_per_tonne']:,.0f}/tonne).")
        return {"reply": reply, "lang": "ta" if ta else "en"}

    # 6. Audit / Worker Changes (anti-cheat)
    if any(k in q for k in ("மாற்ற", "யார்", "திருட்டு", "audit", "change", "cheat", "log", "edit", "cancel")):
        logs = ctx.db.execute(select(AuditLog).where(
            AuditLog.tenant_id == ctx.tenant_id
        ).order_by(AuditLog.timestamp.desc()).limit(5)).scalars().all()
        un = {u.id: u.full_name for u in ctx.db.execute(select(User).where(User.tenant_id == ctx.tenant_id)).scalars()}
        if not logs:
            reply = "இதுவரை எந்த மாற்றங்களும் பதிவு செய்யப்படவில்லை." if ta else "No recent changes recorded."
        else:
            items = [f"{un.get(l.user_id, 'System')} → {l.action} ({l.table_name})" for l in logs]
            if ta:
                reply = f"சமீபத்திய {len(logs)} மாற்றங்கள்: " + " | ".join(items)
            else:
                reply = f"Latest {len(logs)} audit changes: " + " | ".join(items)
        return {"reply": reply, "lang": "ta" if ta else "en"}

    # 7. Alerts
    if any(k in q for k in ("எச்சரிக்கை", "அலர்ட்", "alert", "warning", "fraud")):
        al = get_alerts(today, today, ctx)
        if ta:
            reply = f"இன்று {len(al)} எச்சரிக்கைகள் உள்ளன." + (f" முதல் எச்சரிக்கை: {al[0]['message']}" if al else "")
        else:
            reply = f"There are {len(al)} alerts today." + (f" Latest: {al[0]['message']}" if al else "")
        return {"reply": reply, "lang": "ta" if ta else "en"}

    # Default help
    if ta:
        reply = "வணக்கம்! இன்றைய விற்பனை, பாக்கி தொகை, ஸ்டாக் இருப்பு, டீசல், லாபம் அல்லது எச்சரிக்கைகள் பற்றி கேளுங்கள்."
    else:
        reply = "Hello! Ask me about today's sales/dispatch, outstanding balance, stock, diesel, profit, or alerts."
    return {"reply": reply, "lang": "ta" if ta else "en"}
