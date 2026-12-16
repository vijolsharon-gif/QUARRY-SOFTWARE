import os
from datetime import datetime

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel
from sqlalchemy import func, select

from .. import sync_service
from ..config import settings
from ..deps import Ctx, require
from ..models import SyncQueue

router = APIRouter(prefix="/sync", tags=["sync"])


class PushIn(BaseModel):
    device_id: str
    changes: list[dict]


@router.get("/status")
def status(ctx: Ctx = Depends(require("sync.manage"))):
    q = ctx.db.execute(select(SyncQueue.status, func.count()).where(SyncQueue.tenant_id == ctx.tenant_id)
                       .group_by(SyncQueue.status)).all()
    return {"device_id": settings.device_id, "cloud_configured": bool(settings.cloud_url),
            "queue": {s: n for s, n in q}}


@router.post("/run")
def run(ctx: Ctx = Depends(require("sync.manage"))):
    return sync_service.run_sync(ctx.db, ctx.tenant_id)


@router.post("/push")
def push(body: PushIn, ctx: Ctx = Depends(require("sync.manage"))):
    """Cloud side: receive changes from a local site."""
    results = []
    for ch in body.changes:
        try:
            with ctx.db.begin_nested():
                results.append(sync_service.apply_change(ctx.db, ctx.tenant_id, ch))
        except Exception:
            results.append("failed")
    ctx.db.commit()
    return {"results": ["failed" if r in ("failed", "rejected") else r for r in results]}


@router.get("/pull")
def pull(since: str, ctx: Ctx = Depends(require("sync.manage"))):
    return sync_service.pull_changes(ctx.db, ctx.tenant_id, datetime.fromisoformat(since))


@router.post("/photo")
async def photo(path: str, file: UploadFile = File(...), ctx: Ctx = Depends(require("sync.manage"))):
    full = os.path.realpath(os.path.join(settings.data_dir, path))
    if not full.startswith(os.path.realpath(os.path.join(settings.data_dir, "photos"))) or ".." in path:
        raise HTTPException(400, "Bad path")
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "wb") as f:
        f.write(await file.read())
    return {"ok": True}
