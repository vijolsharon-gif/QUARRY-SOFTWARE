import hashlib
import hmac
from datetime import timedelta

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError, InvalidHashError

from .config import settings
from .models import utcnow

_ph = PasswordHasher()


def hash_secret(s: str) -> str:
    return _ph.hash(s)


def verify_secret(s: str, h: str | None) -> bool:
    if not h:
        return False
    try:
        return _ph.verify(h, s)
    except (VerifyMismatchError, InvalidHashError):
        return False


def make_token(user_id: str, tenant_id: str, minutes: int | None = None) -> str:
    exp = utcnow() + timedelta(minutes=minutes or settings.access_token_minutes)
    return jwt.encode({"sub": user_id, "tid": tenant_id, "exp": exp}, settings.secret_key, algorithm="HS256")


def read_token(token: str) -> dict:
    return jwt.decode(token, settings.secret_key, algorithms=["HS256"])


def ticket_signature(ticket_id: str) -> str:
    """Short HMAC embedded in the ticket QR so a ticket can be verified without login."""
    return hmac.new(settings.secret_key.encode(), ticket_id.encode(), hashlib.sha256).hexdigest()[:20]
