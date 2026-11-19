"""Firebase Cloud Messaging, HTTP v1: an OAuth access token from a service-account-signed RS256 assertion,
then `projects/{id}/messages:send`."""

import json
import logging
from datetime import datetime, timedelta
from typing import Any

import httpx
import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPrivateKey

from app.core.clock import Clock, system_clock
from app.modules.reminders.push import PushMessage, PushResult

logger = logging.getLogger("uyren.reminders.fcm")
DEFAULT_TOKEN_URI = "https://oauth2.googleapis.com/token"  # noqa: S105 (an endpoint, not a secret)
SEND_URL = "https://fcm.googleapis.com/v1/projects/{project}/messages:send"
SCOPE = "https://www.googleapis.com/auth/firebase.messaging"
GRANT_TYPE = "urn:ietf:params:oauth:grant-type:jwt-bearer"
ASSERTION_TTL = timedelta(hours=1)
# An access token is renewed this long before Google says it expires.
RENEW_MARGIN = timedelta(minutes=5)
TIMEOUT_S = 10.0
TOKEN_FIELD = "message.token"  # noqa: S105 (a request field name)
# Android drops a reminder it could not deliver within this time, so a phone that was off never gets it late.
DELIVER_WITHIN_S = 2 * 60 * 60


class _TokenError(Exception):
    pass


def _parse_account(raw: str) -> dict[str, Any]:
    try:
        account = json.loads(raw)
    except ValueError as exc:
        raise ValueError("The FCM service account (UYREN_FCM_SERVICE_ACCOUNT) is not JSON") from exc
    if not isinstance(account, dict):
        raise ValueError("The FCM service account (UYREN_FCM_SERVICE_ACCOUNT) must be a JSON object")
    missing = [k for k in ("project_id", "client_email", "private_key") if not account.get(k)]
    if missing:
        raise ValueError(f"The FCM service account (UYREN_FCM_SERVICE_ACCOUNT) lacks {', '.join(missing)}")
    return account


def _load_rsa_key(pem: str) -> RSAPrivateKey:
    try:
        key = serialization.load_pem_private_key(pem.encode(), password=None)
    except (ValueError, TypeError) as exc:
        raise ValueError("The FCM service account (UYREN_FCM_SERVICE_ACCOUNT) has an unreadable key") from exc
    if not isinstance(key, RSAPrivateKey):
        raise ValueError("The FCM service account (UYREN_FCM_SERVICE_ACCOUNT) key must be RSA")
    return key


def _error_details(response: httpx.Response) -> tuple[set[str], set[str]]:
    """The `status` and FCM `errorCode`s of a Google error body, and the fields any violation names."""
    try:
        error = response.json().get("error", {})
        details = error.get("details", [])
        codes = {error.get("status")} | {d.get("errorCode") for d in details}
        fields = {v.get("field") for d in details for v in d.get("fieldViolations", [])}
    except (ValueError, AttributeError):
        return set(), set()
    return {c for c in codes if isinstance(c, str)}, {f for f in fields if isinstance(f, str)}


def _dead_token(status: int, codes: set[str], fields: set[str]) -> bool:
    """Unregistered, or a bad request that blames the token itself (not any 400: the payload is ours)."""
    if status == httpx.codes.NOT_FOUND:
        return "UNREGISTERED" in codes
    return status == httpx.codes.BAD_REQUEST and "INVALID_ARGUMENT" in codes and TOKEN_FIELD in fields


class FcmSender:
    def __init__(self, service_account: str, client: httpx.AsyncClient, clock: Clock = system_clock) -> None:
        account = _parse_account(service_account)
        self._key = _load_rsa_key(account["private_key"])
        self._key_id = account.get("private_key_id")
        self._email = account["client_email"]
        self._send_url = SEND_URL.format(project=account["project_id"])
        self.token_uri: str = account.get("token_uri") or DEFAULT_TOKEN_URI
        self._client = client
        self._clock = clock
        self._token: tuple[str, datetime] | None = None  # access token, renew after

    def _assertion(self, now: datetime) -> str:
        issued = int(now.timestamp())
        claims = {
            "iss": self._email,
            "scope": SCOPE,
            "aud": self.token_uri,
            "iat": issued,
            "exp": issued + int(ASSERTION_TTL.total_seconds()),
        }
        headers = {"kid": self._key_id} if self._key_id else None
        return jwt.encode(claims, self._key, algorithm="RS256", headers=headers)

    async def _access_token(self) -> str:
        now = self._clock()
        if self._token is not None and now < self._token[1]:
            return self._token[0]
        response = await self._client.post(
            self.token_uri,
            data={"grant_type": GRANT_TYPE, "assertion": self._assertion(now)},
            timeout=TIMEOUT_S,
        )
        if response.status_code != httpx.codes.OK:
            raise _TokenError(f"token exchange answered {response.status_code}")
        body = response.json()
        renew_after = now + timedelta(seconds=int(body["expires_in"])) - RENEW_MARGIN
        self._token = (body["access_token"], renew_after)
        return body["access_token"]

    @staticmethod
    def _payload(token: str, message: PushMessage) -> dict[str, Any]:
        return {
            "message": {
                "token": token,
                "notification": {"title": message.title, "body": message.body},
                "data": dict(message.data),
                "android": {"priority": "high", "ttl": f"{DELIVER_WITHIN_S}s"},
            }
        }

    async def _post(self, token: str, message: PushMessage) -> httpx.Response:
        access = await self._access_token()
        return await self._client.post(
            self._send_url,
            json=self._payload(token, message),
            headers={"authorization": f"Bearer {access}"},
            timeout=TIMEOUT_S,
        )

    async def send(self, token: str, message: PushMessage) -> PushResult:
        try:
            response = await self._post(token, message)
            if response.status_code == httpx.codes.UNAUTHORIZED:
                self._token = None  # refused access token: fetch a new one and try once more
                response = await self._post(token, message)
        except (httpx.HTTPError, _TokenError, KeyError, ValueError) as exc:
            logger.warning("FCM request failed: %s", exc)
            return PushResult.FAILED
        if response.status_code == httpx.codes.OK:
            return PushResult.SENT
        codes, fields = _error_details(response)
        if _dead_token(response.status_code, codes, fields):
            return PushResult.INVALID
        if response.status_code == httpx.codes.UNAUTHORIZED:
            self._token = None
        level = logging.ERROR if response.status_code == httpx.codes.BAD_REQUEST else logging.WARNING
        status, details = response.status_code, sorted(codes | fields)
        logger.log(level, "FCM refused a reminder: %s %s", status, details)
        return PushResult.FAILED
