"""The server template over a mocked HTTP transport."""

import httpx
import pytest

from app.core.config import Settings
from app.modules.remote.firebase import FirebaseRemoteConfig, RemoteConfigUnavailable, build_remote_source
from tests.reminders.keys import service_account

TOKEN_URI = "https://oauth2.example.test/token"
URL = (
    "https://firebaseremoteconfig.googleapis.com/v1/projects/uyren-test"
    "/namespaces/firebase-server/serverRemoteConfig"
)
BODY = {
    "parameters": {
        "free_sets": {"defaultValue": {"value": "3"}, "valueType": "NUMBER"},
        "invite_only": {"defaultValue": {"useInAppDefault": True}},
        "empty": {},
    },
    "version": {"versionNumber": "7"},
}


def source(*answers: httpx.Response, token_status=200, seen=None) -> FirebaseRemoteConfig:
    left = list(answers)

    def handle(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        if str(request.url) == TOKEN_URI:
            return httpx.Response(token_status, json={"access_token": "at", "expires_in": 3600})
        return left.pop(0)

    return FirebaseRemoteConfig(service_account(), httpx.AsyncClient(transport=httpx.MockTransport(handle)))


async def test_the_server_template_is_read_never_the_client_one():
    seen: list[httpx.Request] = []

    template = await source(httpx.Response(200, json=BODY), seen=seen).fetch()

    assert template.version == "7" and template.values == {"free_sets": "3"}
    assert str(seen[-1].url) == URL and seen[-1].headers["authorization"] == "Bearer at"


async def test_a_refused_token_is_renewed_once():
    template = await source(httpx.Response(401), httpx.Response(200, json=BODY)).fetch()

    assert template.version == "7"


@pytest.mark.parametrize(
    "answer",
    [
        httpx.Response(403),
        httpx.Response(500),
        httpx.Response(200, text="<html>"),
        httpx.Response(200, json=[]),
    ],
)
async def test_anything_else_is_unavailable(answer):
    with pytest.raises(RemoteConfigUnavailable):
        await source(answer).fetch()


async def test_a_failed_sign_in_is_unavailable():
    with pytest.raises(RemoteConfigUnavailable):
        await source(token_status=400).fetch()


async def test_a_token_answer_without_a_lifetime_is_unavailable():
    broken = httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda _: httpx.Response(200, json={"access_token": "at", "expires_in": None})
        )
    )
    with pytest.raises(RemoteConfigUnavailable):
        await FirebaseRemoteConfig(service_account(), broken).fetch()


def test_an_unusable_key_turns_the_feature_off_and_is_not_logged(caplog):
    bad = Settings(_env_file=None, env="test", firebase_config_service_account="{secret-paste")

    assert build_remote_source(bad, httpx.AsyncClient()) is None
    assert "UYREN_FIREBASE_CONFIG_SERVICE_ACCOUNT" in caplog.text and "secret-paste" not in caplog.text


def test_it_is_off_without_a_service_account():
    client = httpx.AsyncClient()

    assert build_remote_source(Settings(_env_file=None, env="test"), client) is None
    on = Settings(_env_file=None, env="test", firebase_config_service_account=service_account())
    assert isinstance(build_remote_source(on, client), FirebaseRemoteConfig)
