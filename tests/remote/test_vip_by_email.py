"""VIP by Gmail address: the database holds only one-way codes (docs/remote-config-v1.md)."""

from datetime import UTC, datetime

import pytest
from sqlalchemy import select

from app.modules.identity.models import AuthIdentity
from app.modules.remote.models import RemoteConfig
from tests.identity.test_social_api import google_body, install_verifier
from tests.remote.test_effects import is_vip, publish

GMAIL = "Ali.Bek@gmail.com"


@pytest.fixture(autouse=True)
def social(app, clock):
    clock.now = datetime.now(UTC)  # provider tokens carry real issue times
    install_verifier(app)


async def sign_in(client, sub="000123.abc", **claims) -> dict:
    response = await client.post("/v1/auth/social", json=google_body(sub=sub, **claims))
    assert response.status_code == 200
    return {"Authorization": f"Bearer {response.json()['data']['access_token']}"}


async def test_a_listed_gmail_is_vip_and_another_is_not(app, client):
    listed = await sign_in(client, "one", email=GMAIL, email_verified=True)
    other = await sign_in(client, "two", email="other@gmail.com", email_verified=True)

    await publish(app, vip_users="alibek@gmail.com")

    assert await is_vip(client, listed) and not await is_vip(client, other)
    assert (await client.get("/v1/dev/flags", headers=listed)).json()["data"]["vip"] is True
    await publish(app, vip_users="")
    assert not await is_vip(client, listed)


async def test_someone_listed_before_they_join_is_vip_from_the_start(app, client):
    await publish(app, vip_users=GMAIL)

    assert await is_vip(client, await sign_in(client, email="alibek@gmail.com", email_verified=True))


async def test_a_learner_from_before_is_recognised_at_the_next_sign_in(app, client):
    await publish(app, vip_users=GMAIL)
    auth = await sign_in(client)
    assert not await is_vip(client, auth)

    await sign_in(client, email=GMAIL, email_verified=True)

    assert await is_vip(client, auth)


@pytest.mark.parametrize(
    "claims",
    [
        {"email": GMAIL},
        {"email": GMAIL, "email_verified": False},
        {"email": "ali@mail.kz", "email_verified": True},  # not run by Google, so it may have changed hands
        {"email": 7, "email_verified": True},
        {"email": "broken@@gmail.com", "email_verified": True},
    ],
)
async def test_an_address_google_does_not_vouch_for_never_gives_vip(app, client, claims):
    await publish(app, vip_users=f"{GMAIL}, ali@mail.kz")

    assert not await is_vip(client, await sign_in(client, **claims))


async def test_a_workspace_address_counts(app, client):
    await publish(app, vip_users="ali@school.kz")

    auth = await sign_in(client, email="ali@school.kz", email_verified=True, hd="school.kz")

    assert await is_vip(client, auth)


async def test_the_database_holds_no_address(app, client):
    await sign_in(client, email=GMAIL, email_verified=True)
    await publish(app, vip_users=GMAIL)

    async with app.state.sessionmaker() as session:
        code = await session.scalar(select(AuthIdentity.email_code))
        stored = await session.scalar(select(RemoteConfig.values))

    assert len(code) == 64 and stored == {"vip_users": [f"email:{code}"]}
