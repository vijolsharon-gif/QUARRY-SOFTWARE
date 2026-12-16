from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import audit
from ..db import get_db
from ..deps import Ctx, get_ctx, require, user_perms, user_roles
from ..models import Role, Site, Tenant, User, UserRole
from ..schemas import LoginIn, UserCreate, UserUpdate
from ..security import hash_secret, make_token, verify_secret

router = APIRouter(tags=["auth"])
_fails: dict[str, list[float]] = {}


def _user_out(db, u):
    return {"id": u.id, "username": u.username, "full_name": u.full_name, "language": u.language,
            "site_id": u.site_id, "is_active": u.is_active, "roles": user_roles(db, u.id)}


@router.post("/auth/login")
def login(body: LoginIn, db: Session = Depends(get_db)):
    import time
    key = f"{body.tenant_code}:{body.username}".lower()
    recent = [t for t in _fails.get(key, []) if time.time() - t < 600]
    if len(recent) >= 8:
        raise HTTPException(429, "Too many failed attempts. Try again in 10 minutes.")
    tenant = db.execute(select(Tenant).where(Tenant.code == body.tenant_code)).scalar_one_or_none()
    user = tenant and db.execute(select(User).where(User.tenant_id == tenant.id,
                                                    User.username == body.username)).scalar_one_or_none()
    if not user or not user.is_active or not verify_secret(body.password, user.password_hash):
        _fails[key] = recent + [time.time()]
        raise HTTPException(401, "Invalid credentials")
    _fails.pop(key, None)
    sites = db.execute(select(Site).where(Site.tenant_id == tenant.id)
                       .where(Site.id == user.site_id if user.site_id else True)).scalars().all()
    return {"access_token": make_token(user.id, tenant.id), "token_type": "bearer",
            "user": _user_out(db, user), "permissions": sorted(user_perms(db, user.id)),
            "sites": [{"id": s.id, "name": s.name, "code": s.code} for s in sites]}


@router.get("/auth/me")
def me(ctx: Ctx = Depends(get_ctx)):
    return {"user": _user_out(ctx.db, ctx.user), "permissions": sorted(ctx.perms), "site_id": ctx.site_id}


@router.get("/users")
def list_users(ctx: Ctx = Depends(require("user.manage"))):
    rows = ctx.db.execute(select(User).where(User.tenant_id == ctx.tenant_id).order_by(User.username)).scalars()
    return [_user_out(ctx.db, u) for u in rows]


@router.post("/users", status_code=201)
def create_user(body: UserCreate, ctx: Ctx = Depends(require("user.manage"))):
    db = ctx.db
    if db.execute(select(User.id).where(User.tenant_id == ctx.tenant_id,
                                        User.username == body.username)).first():
        raise HTTPException(409, "Username already exists")
    role = db.execute(select(Role).where(Role.code == body.role)).scalar_one()
    u = audit.create(ctx, User, username=body.username, full_name=body.full_name,
                     password_hash=hash_secret(body.password),
                     pin_hash=hash_secret(body.pin) if body.pin else None,
                     language=body.language, site_id=body.site_id or ctx.site_id)
    audit.create(ctx, UserRole, user_id=u.id, role_id=role.id)
    db.commit()
    return _user_out(db, u)


@router.patch("/users/{user_id}")
def update_user(user_id: str, body: UserUpdate, ctx: Ctx = Depends(require("user.manage"))):
    db = ctx.db
    u = db.get(User, user_id)
    if not u or u.tenant_id != ctx.tenant_id:
        raise HTTPException(404, "User not found")
    ch = body.model_dump(exclude_unset=True)
    role = ch.pop("role", None)
    if "password" in ch:
        ch["password_hash"] = hash_secret(ch.pop("password"))
    if "pin" in ch:
        ch["pin_hash"] = hash_secret(ch.pop("pin"))
    if u.id == ctx.user.id and ch.get("is_active") is False:
        raise HTTPException(422, "You cannot deactivate yourself")
    audit.update(ctx, u, ch)
    if role:
        r = db.execute(select(Role).where(Role.code == role)).scalar_one()
        ur = db.execute(select(UserRole).where(UserRole.user_id == u.id)).scalars().first()
        if ur:                                   # re-point the assignment; nothing is ever deleted
            audit.update(ctx, ur, {"role_id": r.id}, action="role_change")
        else:
            audit.create(ctx, UserRole, action="role_change", user_id=u.id, role_id=r.id)
    db.commit()
    return _user_out(db, u)
