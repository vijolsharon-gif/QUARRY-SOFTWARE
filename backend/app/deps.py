from typing import Optional

import jwt
from fastapi import Depends, Header, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import get_db
from .models import Permission, Role, RolePermission, Site, User, UserRole
from .security import read_token

bearer = HTTPBearer(auto_error=False)


def user_roles(db: Session, user_id: str) -> list[str]:
    return list(db.execute(select(Role.code).join(UserRole, UserRole.role_id == Role.id)
                           .where(UserRole.user_id == user_id)).scalars())


def user_perms(db: Session, user_id: str) -> set[str]:
    q = (select(Permission.code).join(RolePermission, RolePermission.permission_id == Permission.id)
         .join(UserRole, UserRole.role_id == RolePermission.role_id).where(UserRole.user_id == user_id))
    return set(db.execute(q).scalars())


class Ctx:
    def __init__(self, db, user, site_id, perms, roles, ip):
        self.db, self.user, self.site_id, self.perms, self.roles, self.ip = db, user, site_id, perms, roles, ip

    @property
    def tenant_id(self):
        return self.user.tenant_id


def get_ctx(request: Request, creds: Optional[HTTPAuthorizationCredentials] = Depends(bearer),
            db: Session = Depends(get_db), x_site_id: Optional[str] = Header(default=None)) -> Ctx:
    if not creds:
        raise HTTPException(401, "Not authenticated")
    try:
        claims = read_token(creds.credentials)
    except jwt.PyJWTError:
        raise HTTPException(401, "Invalid or expired token")
    user = db.get(User, claims["sub"])
    if not user or not user.is_active or user.tenant_id != claims["tid"]:
        raise HTTPException(401, "User disabled")
    site_id = user.site_id
    if site_id is None:  # tenant-wide user: pick via header, default first site
        q = select(Site).where(Site.tenant_id == user.tenant_id).order_by(Site.created_at)
        if x_site_id:
            q = q.where(Site.id == x_site_id)
        site = db.execute(q).scalars().first()
        if not site:
            raise HTTPException(400, "Unknown site")
        site_id = site.id
    return Ctx(db, user, site_id, user_perms(db, user.id), user_roles(db, user.id),
               request.client.host if request.client else None)


def require(*perms: str):
    """Dependency: caller must hold at least one of the permissions."""
    def dep(ctx: Ctx = Depends(get_ctx)) -> Ctx:
        if not any(p in ctx.perms for p in perms):
            raise HTTPException(403, f"Permission required: {' or '.join(perms)}")
        return ctx
    return dep
