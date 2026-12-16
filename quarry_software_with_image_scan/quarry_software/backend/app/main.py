import os

from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import settings
from .db import get_db
from .models import Weighment
from .routers import ai_agent, auth, billing, compliance, excel, fuel, masters, operations, reports, stock, sync, system, vision, weighbridge
from .security import ticket_signature

if settings.secret_key == "change-me-in-production" and not os.environ.get("PYTEST_CURRENT_TEST"):
    import warnings
    warnings.warn("QMS_SECRET_KEY is the default value - set a long random secret before going live!")

app = FastAPI(title="Quarry & Crusher Management System", version="5.0.0-complete",
              description="Complete Quarry & Crusher Management System (Phases 1-5) with Excel integration.")
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:8000", "http://127.0.0.1:8000"],
                   allow_methods=["*"], allow_headers=["*"])
for r in (auth.router, masters.router, weighbridge.router, billing.router, stock.router, fuel.router,
          operations.router, compliance.router, excel.router, reports.router, reports.dashboard_router,
          ai_agent.router, vision.router, sync.router, system.router):
    app.include_router(r, prefix="/api")


@app.get("/health")
def health():
    return {"status": "ok", "device_id": settings.device_id}


@app.get("/verify/{ticket_id}")
def verify(ticket_id: str, sig: str, db: Session = Depends(get_db)):
    """Public ticket verification target of the QR code. Reveals only non-sensitive facts."""
    if sig != ticket_signature(ticket_id):
        raise HTTPException(404, "Invalid ticket")
    w = db.get(Weighment, ticket_id)
    if not w:
        raise HTTPException(404, "Invalid ticket")
    return {"ticket_no": w.ticket_no, "vehicle": w.vehicle_no, "status": w.status, "net_weight_kg": w.net_weight,
            "completed_at": w.completed_at.isoformat() if w.completed_at else None}


STATIC = os.path.join(os.path.dirname(__file__), "static")
app.mount("/assets", StaticFiles(directory=STATIC), name="assets")


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(os.path.join(STATIC, "index.html"))


@app.get("/owner", include_in_schema=False)
def owner_mobile():
    return FileResponse(os.path.join(STATIC, "owner.html"))
