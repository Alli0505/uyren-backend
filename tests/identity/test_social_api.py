import hashlib
import time
from datetime import UTC, datetime

import httpx
import pytest

from app.modules.identity.service import AuthService
from app.modules.identity.social import APPLE, SocialVerifier
from tests.account.test_deletion import bearer, sign_in
from tests.identity.social_keys import jwks_transport, token

APPLE_ID = "kz.uyren.uyren"
GOOGLE_ID = "123-abc.apps.googleusercontent.com"


def install_verifier(app, google_client_ids=()):
    app.state.social_verifier = SocialVerifier(
        httpx.AsyncClient(transport=jwks_transport()),
        apple_client_ids=(APPLE_ID,),
        google_client_ids=google_client_ids,
        clock=app.state.clock,
    )


@pytest.fixture(autouse=True)
def social(app, clock):
    clock.now = datetime.now(UTC)  # provider tokens carry real issue times
    install_verifier(app)


def apple_body(sub="000123.abc", nonce="n-1", **claims):
    signed = token(
        APPLE.issuers[0], APPLE_ID, sub=sub, nonce=hashlib.sha256(nonce.encode()).hexdigest(), **claims
    )
    return {"provider": "apple", "id_token": signed, "nonce": nonce}


async def test_apple_sign_in_creates_a_learner_once(client):
    first = (await client.post("/v1/auth/social", json=apple_body())).json()["data"]
    second = (await client.post("/v1/auth/social", json=apple_body())).json()["data"]

    assert first["user"]["is_new"] is True and first["user"]["phone"] is None
    assert second["user"]["is_new"] is False and second["user"]["id"] == first["user"]["id"]
    me = await client.get("/v1/me", headers={"Authorization": f"Bearer {second['access_token']}"})
    assert me.json()["data"]["phone"] is None


async def test_different_subjects_are_different_learners(client):
    a = (await client.post("/v1/auth/social", json=apple_body(sub="a"))).json()["data"]
    b = (await client.post("/v1/auth/social", json=apple_body(sub="b"))).json()["data"]

    assert a["user"]["id"] != b["user"]["id"]


async def test_disabled_provider_is_reported(client):
    signed = token("https://accounts.google.com", "x", sub="1")

    response = await client.post("/v1/auth/social", json={"provider": "google", "id_token": signed})

    assert response.status_code == 404 and response.json()["error"]["code"] == "provider_disabled"


async def test_a_phone_less_account_is_deleted_by_signing_in_again(app, client):
    tokens = (await client.post("/v1/auth/social", json=apple_body())).json()["data"]
    headers = {"Authorization": f"Bearer {tokens['access_token']}"}

    requested = (await client.post("/v1/me/delete/request", headers=headers)).json()["data"]
    wrong = await client.post("/v1/me/delete/confirm", headers=headers, json=apple_body(sub="someone-else"))
    right = await client.post("/v1/me/delete/confirm", headers=headers, json=apple_body())

    assert requested == {"method": "provider", "provider": "apple"}
    assert wrong.json()["error"]["code"] == "social_token_invalid"
    assert right.json()["data"] == {"status": "deleted"}
    assert (await client.get("/v1/me", headers=headers)).status_code == 401


async def test_a_deleted_social_account_signs_up_fresh(app, client):
    tokens = (await client.post("/v1/auth/social", json=apple_body())).json()["data"]
    headers = {"Authorization": f"Bearer {tokens['access_token']}"}
    await client.post("/v1/me/delete/request", headers=headers)
    await client.post("/v1/me/delete/confirm", headers=headers, json=apple_body())

    again = (await client.post("/v1/auth/social", json=apple_body())).json()["data"]

    assert again["user"]["is_new"] is True and again["user"]["id"] != tokens["user"]["id"]


async def test_deletion_needs_a_fresh_provider_sign_in(app, client):
    tokens = (await client.post("/v1/auth/social", json=apple_body())).json()["data"]
    headers = {"Authorization": f"Bearer {tokens['access_token']}"}
    await client.post("/v1/me/delete/request", headers=headers)

    stale = await client.post(
        "/v1/me/delete/confirm", headers=headers, json=apple_body(iat=int(time.time()) - 301)
    )

    assert stale.status_code == 401 and stale.json()["error"]["code"] == "social_token_invalid"
    assert (await client.get("/v1/me", headers=headers)).status_code == 200


async def test_a_parallel_first_sign_in_gets_the_same_learner(app, client, monkeypatch):
    winner = (await client.post("/v1/auth/social", json=apple_body())).json()["data"]
    original = AuthService._live_identity
    calls = []

    async def miss_first_lookup(self, provider, subject):
        calls.append(subject)
        return None if len(calls) == 1 else await original(self, provider, subject)

    monkeypatch.setattr(AuthService, "_live_identity", miss_first_lookup)

    loser = await client.post("/v1/auth/social", json=apple_body())

    assert loser.status_code == 200
    assert loser.json()["data"]["user"] == {**winner["user"], "is_new": False}


async def test_social_sign_in_is_rate_limited_per_ip(app, client):
    app.state.settings = app.state.settings.model_copy(update={"social_per_ip_per_hour": 2})

    codes = [(await client.post("/v1/auth/social", json=apple_body())).status_code for _ in range(3)]
    limited = await client.post("/v1/auth/social", json=apple_body())

    assert codes == [200, 200, 429]
    assert limited.json()["error"]["code"] == "rate_limited" and limited.json()["error"]["retry_after_s"] >= 1


async def test_provider_delete_confirm_is_rate_limited_per_ip(app, client):
    tokens = (await client.post("/v1/auth/social", json=apple_body())).json()["data"]
    headers = {"Authorization": f"Bearer {tokens['access_token']}"}
    app.state.settings = app.state.settings.model_copy(update={"social_per_ip_per_hour": 1})

    wrong = await client.post("/v1/me/delete/confirm", headers=headers, json=apple_body(sub="other"))

    assert wrong.status_code == 429 and wrong.json()["error"]["code"] == "rate_limited"


async def test_a_phone_account_cannot_be_deleted_with_a_provider_token(app, client, sender):
    tokens = await sign_in(client, sender)

    response = await client.post("/v1/me/delete/confirm", headers=bearer(tokens), json=apple_body())

    assert response.status_code == 401 and response.json()["error"]["code"] == "social_token_invalid"
    assert (await client.get("/v1/me", headers=bearer(tokens))).status_code == 200


async def test_an_apple_account_cannot_be_deleted_with_a_google_token(app, client):
    install_verifier(app, google_client_ids=(GOOGLE_ID,))
    tokens = (await client.post("/v1/auth/social", json=apple_body())).json()["data"]
    headers = {"Authorization": f"Bearer {tokens['access_token']}"}
    google = token("https://accounts.google.com", GOOGLE_ID, sub="000123.abc")

    response = await client.post(
        "/v1/me/delete/confirm", headers=headers, json={"provider": "google", "id_token": google}
    )

    assert response.status_code == 401 and response.json()["error"]["code"] == "social_token_invalid"
    assert (await client.get("/v1/me", headers=headers)).status_code == 200


async def test_an_apple_account_asked_for_a_code_must_sign_in_again(app, client):
    tokens = (await client.post("/v1/auth/social", json=apple_body())).json()["data"]
    headers = {"Authorization": f"Bearer {tokens['access_token']}"}

    response = await client.post("/v1/me/delete/confirm", headers=headers, json={"code": "123456"})

    assert response.status_code == 409 and response.json()["error"]["code"] == "reauth_required"


async def test_social_sign_in_needs_a_fresh_token(app, client):
    stale = apple_body(iat=int(time.time()) - app.state.settings.social_sign_in_max_age_s - 60)

    response = await client.post("/v1/auth/social", json=stale)

    assert response.status_code == 401 and response.json()["error"]["code"] == "social_token_invalid"
