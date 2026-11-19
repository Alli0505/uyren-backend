"""Apple Push Notification service with token-based auth: an ES256 JWT signed with the .p8 key, renewed
every 50 minutes (Apple refuses tokens older than an hour and throttles renewing more than every 20)."""

import logging
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import quote

import httpx
import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ec import EllipticCurvePrivateKey

from app.core.clock import Clock, system_clock
from app.modules.reminders.push import PushMessage, PushResult

logger = logging.getLogger("uyren.reminders.apns")
PRODUCTION_HOST = "https://api.push.apple.com"
SANDBOX_HOST = "https://api.sandbox.push.apple.com"
TOKEN_RENEW_AFTER = timedelta(minutes=50)
TIMEOUT_S = 10.0
DEAD_TOKEN_REASONS = {"BadDeviceToken", "Unregistered"}
REFUSED_PROVIDER_TOKEN = 403
# Apple drops a reminder it could not deliver within this time, so a phone that was off never gets it late.
DELIVER_WITHIN = timedelta(hours=2)


def load_ec_key(pem: str) -> EllipticCurvePrivateKey:
    """The .p8 key as given in the environment; escaped newlines (`\\n`) are accepted."""
    text = pem.replace("\\n", "\n").strip()
    try:
        key = serialization.load_pem_private_key(text.encode(), password=None)
    except (ValueError, TypeError) as exc:
        raise ValueError("The APNs key (UYREN_APNS_KEY) is not a PEM private key") from exc
    if not isinstance(key, EllipticCurvePrivateKey):
        raise ValueError("The APNs key (UYREN_APNS_KEY) must be an EC (P-256) private key")
    return key


def _reason(response: httpx.Response) -> str | None:
    try:
        body = response.json()
    except ValueError:
        return None
    return body.get("reason") if isinstance(body, dict) else None


class ApnsSender:
    def __init__(
        self,
        key_id: str,
        team_id: str,
        key: str,
        topic: str,
        sandbox: bool,
        client: httpx.AsyncClient,
        clock: Clock = system_clock,
    ) -> None:
        self._key_id = key_id
        self._team_id = team_id
        self._key = load_ec_key(key)
        self._topic = topic
        self._host = SANDBOX_HOST if sandbox else PRODUCTION_HOST
        self._client = client
        self._clock = clock
        self._token: tuple[str, datetime] | None = None

    def _provider_token(self) -> str:
        now = self._clock()
        if self._token is not None and now - self._token[1] < TOKEN_RENEW_AFTER:
            return self._token[0]
        claims = {"iss": self._team_id, "iat": int(now.timestamp())}
        token = jwt.encode(claims, self._key, algorithm="ES256", headers={"kid": self._key_id})
        self._token = (token, now)
        return token

    @staticmethod
    def _payload(message: PushMessage) -> dict[str, Any]:
        aps = {"alert": {"title": message.title, "body": message.body}, "sound": "default"}
        return {"aps": aps, **message.data}

    async def _post(self, token: str, message: PushMessage) -> httpx.Response:
        expires = self._clock() + DELIVER_WITHIN
        headers = {
            "authorization": f"bearer {self._provider_token()}",
            "apns-topic": self._topic,
            "apns-push-type": "alert",
            "apns-priority": "10",
            "apns-expiration": str(int(expires.timestamp())),
        }
        return await self._client.post(
            f"{self._host}/3/device/{quote(token, safe='')}",
            json=self._payload(message),
            headers=headers,
            timeout=TIMEOUT_S,
        )

    async def send(self, token: str, message: PushMessage) -> PushResult:
        try:
            response = await self._post(token, message)
            if response.status_code == REFUSED_PROVIDER_TOKEN:
                self._token = None  # expired or refused: sign a new one and try once more
                response = await self._post(token, message)
        except httpx.HTTPError as exc:
            logger.warning("APNs request failed: %s", exc)
            return PushResult.FAILED
        if response.status_code == httpx.codes.OK:
            return PushResult.SENT
        reason = _reason(response)
        if reason in DEAD_TOKEN_REASONS or response.status_code == httpx.codes.GONE:
            return PushResult.INVALID
        if response.status_code == REFUSED_PROVIDER_TOKEN:
            self._token = None
        logger.warning("APNs refused a reminder: %s %s", response.status_code, reason)
        return PushResult.FAILED
