"""OAuth access tokens for Google APIs from a service account: a signed RS256 assertion, exchanged and kept
until shortly before it expires."""

import json
from datetime import datetime, timedelta
from typing import Any

import httpx
import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPrivateKey

from app.core.clock import Clock, system_clock

DEFAULT_TOKEN_URI = "https://oauth2.googleapis.com/token"  # noqa: S105 (an endpoint, not a secret)
GRANT_TYPE = "urn:ietf:params:oauth:grant-type:jwt-bearer"
ASSERTION_TTL = timedelta(hours=1)
# An access token is renewed this long before Google says it expires.
RENEW_MARGIN = timedelta(minutes=5)
TIMEOUT_S = 10.0


class GoogleTokenError(Exception):
    pass


def _parse_account(raw: str, label: str) -> dict[str, Any]:
    try:
        account = json.loads(raw)
    except ValueError as exc:
        raise ValueError(f"The {label} is not JSON") from exc
    if not isinstance(account, dict):
        raise ValueError(f"The {label} must be a JSON object")
    missing = [k for k in ("project_id", "client_email", "private_key") if not account.get(k)]
    if missing:
        raise ValueError(f"The {label} lacks {', '.join(missing)}")
    return account


def _load_rsa_key(pem: str, label: str) -> RSAPrivateKey:
    try:
        key = serialization.load_pem_private_key(pem.encode(), password=None)
    except (ValueError, TypeError) as exc:
        raise ValueError(f"The {label} has an unreadable key") from exc
    if not isinstance(key, RSAPrivateKey):
        raise ValueError(f"The {label} key must be RSA")
    return key


class ServiceAccountTokens:
    """`label` names the setting in error messages, e.g. "FCM service account (UYREN_FCM_SERVICE_ACCOUNT)"."""

    def __init__(
        self,
        service_account: str,
        scope: str,
        client: httpx.AsyncClient,
        clock: Clock = system_clock,
        *,
        label: str,
    ) -> None:
        account = _parse_account(service_account, label)
        self._key = _load_rsa_key(account["private_key"], label)
        self._key_id = account.get("private_key_id")
        self._email = account["client_email"]
        self._scope = scope
        self.project_id: str = account["project_id"]
        self.token_uri: str = account.get("token_uri") or DEFAULT_TOKEN_URI
        self._client = client
        self._clock = clock
        self._token: tuple[str, datetime] | None = None  # access token, renew after

    def _assertion(self, now: datetime) -> str:
        issued = int(now.timestamp())
        claims = {
            "iss": self._email,
            "scope": self._scope,
            "aud": self.token_uri,
            "iat": issued,
            "exp": issued + int(ASSERTION_TTL.total_seconds()),
        }
        headers = {"kid": self._key_id} if self._key_id else None
        return jwt.encode(claims, self._key, algorithm="RS256", headers=headers)

    def forget(self) -> None:
        """Google refused the kept token: the next call asks for a new one."""
        self._token = None

    async def access_token(self) -> str:
        now = self._clock()
        if self._token is not None and now < self._token[1]:
            return self._token[0]
        response = await self._client.post(
            self.token_uri,
            data={"grant_type": GRANT_TYPE, "assertion": self._assertion(now)},
            timeout=TIMEOUT_S,
        )
        if response.status_code != httpx.codes.OK:
            raise GoogleTokenError(f"token exchange answered {response.status_code}")
        body = response.json()
        renew_after = now + timedelta(seconds=int(body["expires_in"])) - RENEW_MARGIN
        self._token = (body["access_token"], renew_after)
        return body["access_token"]
