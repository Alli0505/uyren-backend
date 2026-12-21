"""Reads the Firebase Remote Config *server* template (docs/remote-config-v1.md).

The server template is a separate, private set of parameters: it is read with a service account and never sent
to phones. The client template, which every phone can read, must never hold learner ids.
"""

import logging
from dataclasses import dataclass
from typing import Any, Protocol

import httpx

from app.core.clock import Clock, system_clock
from app.core.config import Settings
from app.core.google_auth import GoogleTokenError, ServiceAccountTokens

logger = logging.getLogger("uyren.remote")
SCOPE = "https://www.googleapis.com/auth/cloud-platform"  # the API's only scope; the IAM role limits it
TEMPLATE_URL = (
    "https://firebaseremoteconfig.googleapis.com/v1/projects/{project}"
    "/namespaces/firebase-server/serverRemoteConfig"
)
ACCOUNT_LABEL = "Remote Config service account (UYREN_FIREBASE_CONFIG_SERVICE_ACCOUNT)"
TIMEOUT_S = 10.0


class RemoteConfigUnavailable(Exception):
    pass


@dataclass(frozen=True)
class Template:
    version: str | None
    values: dict[str, str]  # parameters that have a default value


class RemoteSource(Protocol):
    async def fetch(self) -> Template: ...


def _template(body: Any) -> Template:
    try:
        parameters = body.get("parameters") or {}
        defaults = {name: p.get("defaultValue") or {} for name, p in parameters.items()}
        version = (body.get("version") or {}).get("versionNumber")
        values = {
            name: value["value"]
            for name, value in defaults.items()
            if isinstance(value.get("value"), str) and not value.get("useInAppDefault")
        }
    except AttributeError as exc:
        raise RemoteConfigUnavailable("unexpected template shape") from exc
    return Template(version=str(version) if version is not None else None, values=values)


class FirebaseRemoteConfig:
    def __init__(self, service_account: str, client: httpx.AsyncClient, clock: Clock = system_clock) -> None:
        self._tokens = ServiceAccountTokens(service_account, SCOPE, client, clock, label=ACCOUNT_LABEL)
        self._url = TEMPLATE_URL.format(project=self._tokens.project_id)
        self._client = client

    async def _get(self) -> httpx.Response:
        access = await self._tokens.access_token()
        return await self._client.get(
            self._url, headers={"authorization": f"Bearer {access}"}, timeout=TIMEOUT_S
        )

    async def fetch(self) -> Template:
        try:
            response = await self._get()
            if response.status_code == httpx.codes.UNAUTHORIZED:
                self._tokens.forget()
                response = await self._get()
            if response.status_code != httpx.codes.OK:
                raise RemoteConfigUnavailable(f"Firebase answered {response.status_code}")
            return _template(response.json())
        except (httpx.HTTPError, GoogleTokenError, KeyError, TypeError, ValueError) as exc:
            raise RemoteConfigUnavailable(str(exc) or type(exc).__name__) from exc


def build_remote_source(settings: Settings, client: httpx.AsyncClient) -> RemoteSource | None:
    """None when no key is set, or when it is unusable: grading and reminders must not stop for it."""
    account = settings.firebase_config_service_account
    if account is None:
        return None
    try:
        return FirebaseRemoteConfig(account.get_secret_value(), client)
    except ValueError as exc:
        logger.error("Firebase settings are off: %s", exc)
        return None
