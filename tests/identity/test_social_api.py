import hashlib
import time
from datetime import UTC, datetime

import httpx
import pytest

from app.modules.identity.service import AuthService
from app.modules.identity.social import APPLE, SocialVerifier
from tests.identity.social_keys import jwks_transport, token

APPLE_ID = "kz.uyren.uyren"
GOOGLE_ID = "123-abc.apps.googleusercontent.com"


def install_verifier(app, google_client_ids=(GOOGLE_ID,), apple_client_ids=(APPLE_ID,)):
    app.state.social_verifier = SocialVerifier(
        httpx.AsyncClient(transport=jwks_transport()),
        apple_client_ids=apple_client_ids,
        google_client_ids=google_client_ids,
        clock=app.state.clock,
    )


@pytest.fixture(autouse=True)
def social(app, clock):
    clock.now = datetime.now(UTC)  # provider tokens carry real issue times
    install_verifier(app)


def google_body(sub="000123.abc", nonce=None, invite_code=None, **claims):
    signed = token(
        "https://accounts.google.com", GOOGLE_ID, sub=sub, **({"nonce": nonce} if nonce else {}), **claims
    )
    body = {"provider": "google", "id_token": signed, **({"nonce": nonce} if nonce else {})}
    return {**body, "invite_code": invite_code} if invite_code else body


async def test_google_sign_in_creates_a_learner_once(client):
    first = (await client.post("/v1/auth/social", json=google_body())).json()["data"]
    second = (await client.post("/v1/auth/social", json=google_body())).json()["data"]

    assert first["user"] == {"id": first["user"]["id"], "is_new": True}
    assert second["user"]["is_new"] is False and second["user"]["id"] == first["user"]["id"]
    me = await client.get("/v1/me", headers={"Authorization": f"Bearer {second['access_token']}"})
    assert "phone" not in me.json()["data"]


async def test_different_subjects_are_different_learners(client):
    a = (await client.post("/v1/auth/social", json=google_body(sub="a"))).json()["data"]
    b = (await client.post("/v1/auth/social", json=google_body(sub="b"))).json()["data"]

    assert a["user"]["id"] != b["user"]["id"]


async def test_disabled_provider_is_reported(app, client):
    install_verifier(app, google_client_ids=())

    response = await client.post("/v1/auth/social", json=google_body())

    assert response.status_code == 404 and response.json()["error"]["code"] == "provider_disabled"


def apple_body(sub="000123.abc", nonce="n-1"):
    signed = token(APPLE.issuers[0], APPLE_ID, sub=sub, nonce=hashlib.sha256(nonce.encode()).hexdigest())
    return {"provider": "apple", "id_token": signed, "nonce": nonce}


async def test_apple_sign_in_creates_a_learner_once(client):
    first = (await client.post("/v1/auth/social", json=apple_body())).json()["data"]
    second = (await client.post("/v1/auth/social", json=apple_body())).json()["data"]

    assert first["user"]["is_new"] is True
    assert second["user"]["is_new"] is False and second["user"]["id"] == first["user"]["id"]


async def test_the_same_subject_on_apple_and_google_is_two_learners(client):
    apple = (await client.post("/v1/auth/social", json=apple_body(sub="same"))).json()["data"]
    google = (await client.post("/v1/auth/social", json=google_body(sub="same"))).json()["data"]

    assert apple["user"]["id"] != google["user"]["id"]


async def test_apple_without_a_configured_app_is_disabled(app, client):
    install_verifier(app, apple_client_ids=())

    response = await client.post("/v1/auth/social", json=apple_body())

    assert response.status_code == 404 and response.json()["error"]["code"] == "provider_disabled"


async def test_a_deleted_social_account_signs_up_fresh(app, client):
    tokens = (await client.post("/v1/auth/social", json=google_body())).json()["data"]
    headers = {"Authorization": f"Bearer {tokens['access_token']}"}
    deleted = await client.post("/v1/me/delete", headers=headers)

    again = (await client.post("/v1/auth/social", json=google_body())).json()["data"]

    assert deleted.json()["data"] == {"status": "deleted"}
    assert (await client.get("/v1/me", headers=headers)).status_code == 401
    assert again["user"]["is_new"] is True and again["user"]["id"] != tokens["user"]["id"]


async def test_a_parallel_first_sign_in_gets_the_same_learner(app, client, monkeypatch):
    winner = (await client.post("/v1/auth/social", json=google_body())).json()["data"]
    original = AuthService._live_identity
    calls = []

    async def miss_first_lookup(self, provider, subject):
        calls.append(subject)
        return None if len(calls) == 1 else await original(self, provider, subject)

    monkeypatch.setattr(AuthService, "_live_identity", miss_first_lookup)

    loser = await client.post("/v1/auth/social", json=google_body())

    assert loser.status_code == 200
    assert loser.json()["data"]["user"] == {**winner["user"], "is_new": False}


async def test_social_sign_in_is_rate_limited_per_ip(app, client):
    app.state.settings = app.state.settings.model_copy(update={"social_per_ip_per_hour": 2})

    codes = [(await client.post("/v1/auth/social", json=google_body())).status_code for _ in range(3)]
    limited = await client.post("/v1/auth/social", json=google_body())

    assert codes == [200, 200, 429]
    assert limited.json()["error"]["code"] == "rate_limited" and limited.json()["error"]["retry_after_s"] >= 1


async def test_social_sign_in_needs_a_fresh_token(app, client):
    stale = google_body(iat=int(time.time()) - app.state.settings.social_sign_in_max_age_s - 60)

    response = await client.post("/v1/auth/social", json=stale)

    assert response.status_code == 401 and response.json()["error"]["code"] == "social_token_invalid"
