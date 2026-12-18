"""Session tokens: sign-in (through the dev stand-in for Google), refresh rotation and logout."""

import pytest

from tests.sign_in import sign_in


async def login(client, account="learner-7011234567"):
    return await sign_in(client, account)


async def test_sign_in_creates_the_learner_once_and_returns_tokens(client):
    first = await login(client)

    assert first.status_code == 200
    data = first.json()["data"]
    assert data["token_type"] == "bearer"
    assert data["expires_in_s"] == 900
    assert set(data["user"]) == {"id", "is_new"}
    assert data["user"]["is_new"] is True

    second = await login(client)
    assert second.json()["data"]["user"]["is_new"] is False
    assert second.json()["data"]["user"]["id"] == data["user"]["id"]


@pytest.mark.parametrize("path", ["/v1/auth/otp/request", "/v1/auth/otp/verify"])
async def test_the_sms_code_endpoints_are_gone(client, path):
    response = await client.post(path, json={"phone": "+77011234567", "code": "123456"})

    assert response.status_code == 404


async def test_me_requires_a_token(client):
    response = await client.get("/v1/me")

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "token_invalid"


async def test_me_returns_profile_with_no_consent(client):
    tokens = (await login(client)).json()["data"]

    response = await client.get("/v1/me", headers={"Authorization": f"Bearer {tokens['access_token']}"})

    assert response.status_code == 200
    me = response.json()["data"]
    assert "phone" not in me
    assert me["consent"] == {"status": "none", "version": None}


async def test_refresh_rotates_and_old_token_is_spent(client):
    tokens = (await login(client)).json()["data"]

    rotated = await client.post("/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert rotated.status_code == 200
    new_tokens = rotated.json()["data"]
    assert new_tokens["refresh_token"] != tokens["refresh_token"]

    me = await client.get("/v1/me", headers={"Authorization": f"Bearer {new_tokens['access_token']}"})
    assert me.status_code == 200


async def test_reusing_a_spent_refresh_token_revokes_the_whole_family(client):
    tokens = (await login(client)).json()["data"]
    rotated = (await client.post("/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]})).json()

    reuse = await client.post("/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert reuse.status_code == 401
    assert reuse.json()["error"]["code"] == "token_invalid"

    after = await client.post("/v1/auth/refresh", json={"refresh_token": rotated["data"]["refresh_token"]})
    assert after.status_code == 401


async def test_expired_refresh_token_is_refused(client, clock, settings):
    tokens = (await login(client)).json()["data"]
    clock.advance(seconds=settings.refresh_token_ttl_s + 1)

    response = await client.post("/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]})

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "token_expired"


async def test_logout_revokes_refresh_token(client):
    tokens = (await login(client)).json()["data"]

    out = await client.post("/v1/auth/logout", json={"refresh_token": tokens["refresh_token"]})
    assert out.status_code == 200

    again = await client.post("/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert again.status_code == 401


async def test_unknown_refresh_token_is_invalid(client):
    response = await client.post("/v1/auth/refresh", json={"refresh_token": "x" * 43})

    assert response.json()["error"]["code"] == "token_invalid"


async def test_a_deleted_account_can_sign_up_again(client, app):
    from sqlalchemy import update

    from app.modules.identity.models import User

    first = (await login(client)).json()["data"]["user"]
    async with app.state.sessionmaker() as session:
        await session.execute(update(User).values(deleted_at=User.created_at))
        await session.commit()

    second = (await login(client)).json()["data"]["user"]

    assert second["is_new"] is True and second["id"] != first["id"]
