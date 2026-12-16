import json
import os

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select

from .. import audit
from ..config import settings
from ..deps import Ctx, get_ctx, require
from ..models import Setting
from ..services import scale

router = APIRouter(tags=["system"])
I18N_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "i18n")


@router.get("/i18n/{lang}")
def i18n(lang: str):
    if lang not in ("en", "ta"):
        raise HTTPException(404, "Unsupported language")
    with open(os.path.join(I18N_DIR, f"{lang}.json"), encoding="utf-8") as f:
        return json.load(f)


# ---- weight indicator --------------------------------------------------------------------
@router.get("/scale/reading")
def reading(ctx: Ctx = Depends(require("weighment.create"))):
    try:
        r = scale.get_scale().read()
    except scale.ScaleError as e:
        raise HTTPException(503, str(e))
    return {"weight": r.weight, "stable": r.stable, "mode": settings.scale_mode}


class SimIn(BaseModel):
    weight: int
    stable: bool = True


@router.post("/scale/simulator")
def set_simulator(body: SimIn, ctx: Ctx = Depends(require("weighment.create"))):
    if settings.scale_mode != "simulator":
        raise HTTPException(409, "Simulator is disabled (QMS_SCALE_MODE is not 'simulator')")
    scale.get_scale().set(body.weight, body.stable)
    return {"weight": body.weight, "stable": body.stable}


# ---- settings -------------------------------------------------------------------------------
class SettingIn(BaseModel):
    key: str
    value: object
    site_wide: bool = True


@router.get("/settings")
def list_settings(ctx: Ctx = Depends(require("settings.manage"))):
    rows = ctx.db.execute(select(Setting).where(Setting.tenant_id == ctx.tenant_id)).scalars()
    return [{"key": s.key, "value": (s.value or {}).get("v"), "site_id": s.site_id} for s in rows]


@router.put("/settings")
def put_setting(body: SettingIn, ctx: Ctx = Depends(require("settings.manage"))):
    site = ctx.site_id if body.site_wide else None
    s = ctx.db.execute(select(Setting).where(Setting.tenant_id == ctx.tenant_id, Setting.key == body.key,
                                             Setting.site_id == site if site else Setting.site_id.is_(None))).scalar_one_or_none()
    if s:
        audit.update(ctx, s, {"value": {"v": body.value}}, action="setting_change")
    else:
        audit.create(ctx, Setting, action="setting_change", key=body.key, value={"v": body.value}, site_id=site)
    ctx.db.commit()
    return {"key": body.key, "value": body.value}
