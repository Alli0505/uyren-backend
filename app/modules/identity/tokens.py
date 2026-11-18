"""Short-lived JWT access tokens and opaque, hashed refresh tokens."""

import hashlib
import secrets
import uuid
from datetime import timedelta

import jwt

from app.core.clock import Clock
from app.core.config import Settings
from app.core.errors import AppError

_ALGORITHM = "HS256"


class AccessTokens:
    def __init__(self, settings: Settings, clock: Clock) -> None:
        self._settings = settings
        self._clock = clock

    def issue(self, user_id: uuid.UUID) -> str:
        now = self._clock()
        claims = {
            "sub": str(user_id),
            "iss": self._settings.jwt_issuer,
            "typ": "access",
            "iat": int(now.timestamp()),
            "exp": int((now + timedelta(seconds=self._settings.access_token_ttl_s)).timestamp()),
            "jti": secrets.token_hex(8),
        }
        return jwt.encode(claims, self._settings.jwt_secret, algorithm=_ALGORITHM)

    def decode(self, token: str) -> uuid.UUID:
        try:
            claims = jwt.decode(
                token,
                self._settings.jwt_secret,
                algorithms=[_ALGORITHM],
                issuer=self._settings.jwt_issuer,
                options={"require": ["sub", "exp", "iss"], "verify_exp": False},
            )
            if claims.get("typ") != "access":
                raise AppError("token_invalid", "Sign in again.", 401)
            if claims["exp"] <= self._clock().timestamp():
                raise AppError("token_expired", "The session has expired.", 401)
            return uuid.UUID(claims["sub"])
        except (jwt.InvalidTokenError, ValueError) as exc:
            raise AppError("token_invalid", "Sign in again.", 401) from exc


def new_refresh_token() -> str:
    return secrets.token_urlsafe(32)


def hash_refresh_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()
