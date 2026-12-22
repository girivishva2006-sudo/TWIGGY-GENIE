from datetime import UTC, datetime, timedelta
from secrets import token_urlsafe
from uuid import UUID

import jwt
from argon2 import PasswordHasher, Type
from argon2.exceptions import VerificationError

from .database import settings

hasher = PasswordHasher(type=Type.ID)
_dummy_hash = hasher.hash(token_urlsafe(32))


def verify_password(stored: str | None, password: str) -> bool:
    try:
        return hasher.verify(stored or _dummy_hash, password) and stored is not None
    except VerificationError:
        return False


def issue_token(user_id: UUID) -> str:
    now = datetime.now(UTC)
    return jwt.encode(
        {"sub": str(user_id), "iat": now, "exp": now + timedelta(minutes=settings.token_minutes)},
        settings.jwt_secret.get_secret_value(), algorithm="HS256",
    )


def token_subject(token: str) -> UUID:
    claims = jwt.decode(
        token, settings.jwt_secret.get_secret_value(), algorithms=["HS256"],
        options={"require": ["sub", "iat", "exp"]},
    )
    return UUID(claims["sub"])
