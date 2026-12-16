"""Image -> form auto-fill: number plates, slips/challans, indicator displays."""
import os
import re
from datetime import datetime
from difflib import SequenceMatcher
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from PIL import Image
from sqlalchemy import select

from .. import audit
from ..config import settings
from ..deps import Ctx, require
from ..models import Customer, Destination, Driver, Material, Vehicle, uid
from ..services import camera, vision

router = APIRouter(tags=["vision"])
PERM = ("weighment.create", "master.quick_add")


def norm(s) -> str:
    return re.sub(r"[^a-z0-9\u0B80-\u0BFF]", "", str(s or "").lower())


def _ratio(a: str, b: str) -> float:
    a, b = norm(a), norm(b)
    if not a or not b:
        return 0.0
    r = SequenceMatcher(None, a, b).ratio()
    if len(a) >= 4 and (a in b or b in a):
        r = max(r, 0.85)
    return r


def _best(name, rows, label, thr=0.72):
    scored = sorted(((_ratio(name, label(r)), r) for r in rows), key=lambda x: -x[0])
    if scored and scored[0][0] >= thr:
        s, r = scored[0]
        return r, round(s, 2)
    return None, 0.0


def match_material(name: str, mats: list):
    n = norm(name)
    for m in mats:
        if n and n in (norm(m.code), norm(m.name), norm(m.name_ta)):
            return m, 1.0
    size = re.search(r"(\d{1,2})\s*mm", str(name).lower())
    if size:
        for m in mats:
            if norm(m.code) == f"{size.group(1)}mm":
                return m, 0.95
    if re.search(r"m\s*-?\s*sand|manufactured\s*sand|robo", str(name).lower()):
        for m in mats:
            if norm(m.code) == "msand":
                return m, 0.9
    cands = [(max(_ratio(name, m.code), _ratio(name, m.name), _ratio(name, m.name_ta or "")), m) for m in mats]
    cands.sort(key=lambda x: -x[0])
    return (cands[0][1], round(cands[0][0], 2)) if cands and cands[0][0] >= 0.7 else (None, 0.0)


def build_matches(ctx: Ctx, f: dict) -> dict:
    """Link what was read to the tenant's masters. Never creates anything."""
    db, tid, out = ctx.db, ctx.tenant_id, {}
    act = lambda M: db.execute(select(M).where(M.tenant_id == tid, M.status == "active")).scalars().all()
    if f.get("vehicle_number"):
        num = re.sub(r"[^A-Z0-9]", "", str(f["vehicle_number"]).upper())
        vs = act(Vehicle)
        exact = next((v for v in vs if v.number == num), None)
        sugg = [v.number for v in sorted(vs, key=lambda v: -_ratio(num, v.number))
                if v.number != num and len(v.number) == len(num) and _ratio(num, v.number) >= 0.85][:3]
        out["vehicle"] = {"number": num, "registered": bool(exact), "id": exact.id if exact else None,
                          "default_tare_weight": exact.default_tare_weight if exact else None,
                          "tare_updated_at": exact.tare_updated_at.isoformat() if exact and exact.tare_updated_at else None,
                          "similar_registered": sugg}
    custs = act(Customer)
    c, sc = None, 0.0
    if f.get("gstin"):
        c = next((x for x in custs if (x.gstin or "").upper() == str(f["gstin"]).upper()), None)
        sc = 1.0 if c else 0.0
    if not c and f.get("phone"):
        ph = re.sub(r"\D", "", str(f["phone"]))[-10:]
        c = next((x for x in custs if ph and re.sub(r"\D", "", x.phone or "")[-10:] == ph), None)
        sc = 1.0 if c else 0.0
    if not c and f.get("customer"):
        c, sc = _best(f["customer"], custs, lambda x: x.name)
    if c:
        out["customer"] = {"id": c.id, "name": c.name, "score": sc, "type": c.type}
    elif f.get("customer"):
        out["customer"] = {"id": None, "name": f["customer"], "score": 0.0, "not_found": True}
    if f.get("material"):
        m, sc = match_material(f["material"], act(Material))
        out["material"] = {"id": m.id, "name": m.name, "score": sc} if m else {"id": None, "name": f["material"], "score": 0.0, "not_found": True}
    for key, M in (("driver", Driver), ("destination", Destination)):
        if f.get(key):
            r, sc = _best(f[key], act(M), lambda x: x.name)
            out[key] = {"id": r.id, "name": r.name, "score": sc} if r else {"id": None, "name": f[key], "score": 0.0, "not_found": True}
    return out


def _finish(ctx: Ctx, result: dict, raw: bytes, source: str) -> dict:
    result["matches"] = build_matches(ctx, result["fields"])
    scan_id = uid()
    try:                                                           # keep the evidence image next to the audit entry
        ext = (Image.open(__import__("io").BytesIO(raw)).format or "JPEG").lower().replace("jpeg", "jpg")
        rel = os.path.join("scans", ctx.tenant_id, datetime.utcnow().strftime("%Y%m%d"), f"{scan_id}.{ext}")
        os.makedirs(os.path.dirname(os.path.join(settings.data_dir, rel)), exist_ok=True)
        with open(os.path.join(settings.data_dir, rel), "wb") as fh:
            fh.write(raw)
    except Exception:
        rel = None
    audit.record(ctx, "image_scan", table="vision_scans", record_id=scan_id,
                 new={"source": source, "provider": result["provider"], "kind": result["kind"],
                      "confidence": result["confidence"], "fields": result["fields"], "file": rel})
    ctx.db.commit()
    return result | {"scan_id": scan_id}


@router.get("/vision/status")
def status(ctx: Ctx = Depends(require(*PERM))):
    claude = settings.vision_provider in ("auto", "claude") and bool(settings.vision_api_key)
    return {"provider": "claude" if claude else "tesseract", "offline_ocr": vision.tesseract_available(),
            "model": settings.vision_model if claude else None,
            "ready": claude or vision.tesseract_available()}


@router.post("/vision/analyze")
def analyze(file: UploadFile = File(...), kind: Literal["auto", "vehicle", "slip", "indicator"] = Form("auto"),
            ctx: Ctx = Depends(require(*PERM))):
    raw = file.file.read(vision.MAX_BYTES + 1)
    try:
        res = vision.analyze(raw, kind)
    except vision.VisionError as e:
        raise HTTPException(422 if "image" in str(e).lower() else 503, str(e))
    return _finish(ctx, res, raw, "upload")


@router.post("/vision/from-camera")
def from_camera(cam: Literal["front", "rear"] = Query("front"), ctx: Ctx = Depends(require(*PERM))):
    """Grab a live frame from the weighbridge camera and read the number plate (ANPR-lite)."""
    try:
        raw = camera.snapshot_bytes(cam)
    except Exception as e:
        raise HTTPException(503, f"Camera not available: {e}")
    try:
        res = vision.analyze(raw, "vehicle")
    except vision.VisionError as e:
        raise HTTPException(503, str(e))
    return _finish(ctx, res, raw, f"camera-{cam}")
