"""Firebase Cloud Messaging, HTTP v1: an OAuth access token from a service-account-signed RS256 assertion,
then `projects/{id}/messages:send`."""

import logging
from typing import Any

import httpx

from app.core.clock import Clock, system_clock
from app.core.google_auth import GoogleTokenError, ServiceAccountTokens
from app.modules.reminders.push import PushMessage, PushResult

logger = logging.getLogger("uyren.reminders.fcm")
SEND_URL = "https://fcm.googleapis.com/v1/projects/{project}/messages:send"
SCOPE = "https://www.googleapis.com/auth/firebase.messaging"
ACCOUNT_LABEL = "FCM service account (UYREN_FCM_SERVICE_ACCOUNT)"
TIMEOUT_S = 10.0
TOKEN_FIELD = "message.token"  # noqa: S105 (a request field name)
# Android drops a reminder it could not deliver within this time, so a phone that was off never gets it late.
DELIVER_WITHIN_S = 2 * 60 * 60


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
        self._tokens = ServiceAccountTokens(service_account, SCOPE, client, clock, label=ACCOUNT_LABEL)
        self._send_url = SEND_URL.format(project=self._tokens.project_id)
        self._client = client

    @property
    def token_uri(self) -> str:
        return self._tokens.token_uri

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
        access = await self._tokens.access_token()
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
                self._tokens.forget()  # refused access token: fetch a new one and try once more
                response = await self._post(token, message)
        except (httpx.HTTPError, GoogleTokenError, KeyError, ValueError) as exc:
            logger.warning("FCM request failed: %s", exc)
            return PushResult.FAILED
        if response.status_code == httpx.codes.OK:
            return PushResult.SENT
        codes, fields = _error_details(response)
        if _dead_token(response.status_code, codes, fields):
            return PushResult.INVALID
        if response.status_code == httpx.codes.UNAUTHORIZED:
            self._tokens.forget()
        level = logging.ERROR if response.status_code == httpx.codes.BAD_REQUEST else logging.WARNING
        status, details = response.status_code, sorted(codes | fields)
        logger.log(level, "FCM refused a reminder: %s %s", status, details)
        return PushResult.FAILED
