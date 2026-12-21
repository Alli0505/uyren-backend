"""A short-lived signed ticket: "this browser has just proved it owns this account, and may delete it"."""

import uuid
from datetime import timedelta

import jwt

from app.core.clock import Clock
from app.core.config import Settings

_ALGORITHM = "HS256"
_TYPE = "delete_account"  # app tokens say `access`, so neither can stand in for the other
TICKET_TTL_S = 600


class DeletionTickets:
    def __init__(self, settings: Settings, clock: Clock) -> None:
        self._settings = settings
        self._clock = clock

    def issue(self, user_id: uuid.UUID) -> str:
        claims = {
            "sub": str(user_id),
            "iss": self._settings.jwt_issuer,
            "typ": _TYPE,
            "exp": int((self._clock() + timedelta(seconds=TICKET_TTL_S)).timestamp()),
        }
        return jwt.encode(claims, self._settings.jwt_secret, algorithm=_ALGORITHM)

    def read(self, ticket: str) -> uuid.UUID | None:
        """The account the ticket is for; None when it is broken, too old or not a ticket."""
        try:
            claims = jwt.decode(
                ticket,
                self._settings.jwt_secret,
                algorithms=[_ALGORITHM],
                issuer=self._settings.jwt_issuer,
                options={"require": ["sub", "exp", "iss"], "verify_exp": False},
            )
            if claims.get("typ") != _TYPE or claims["exp"] <= self._clock().timestamp():
                return None
            return uuid.UUID(claims["sub"])
        except (jwt.InvalidTokenError, ValueError):
            return None
