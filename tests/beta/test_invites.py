"""Invite-only sign-up in beta mode (docs/beta-v1.md)."""

import asyncio
import hashlib
from datetime import UTC, datetime

import httpx
import pytest
from sqlalchemy import func, select

from app.modules.beta.invites import ALPHABET, CODE_LENGTH, normalize_code
from app.modules.beta.models import Invite, InviteUse
from app.modules.identity.models import User
from app.modules.identity.social import APPLE, SocialVerifier
from tests.beta.helpers import beta_on, expired_invite, invite, sign_up
from tests.identity.social_keys import jwks_transport, token

ACCOUNT = "learner-7011234567"
OTHER = "learner-7017654321"
APPLE_ID = "kz.uyren.uyren"


async def uses_of(app, code) -> int:
    async with app.state.sessionmaker() as session:
        return await session.scalar(select(Invite.uses).where(Invite.code == code))


async def users(app) -> int:
    async with app.state.sessionmaker() as session:
        return await session.scalar(select(func.count()).select_from(User))


def error(response) -> str:
    return response.json()["error"]["code"]


def test_codes_are_eight_unambiguous_characters():
    assert CODE_LENGTH == 8 and not set("01OI") & set(ALPHABET)
    assert normalize_code(" abcd-2345 ") == "ABCD2345"


async def test_outside_beta_mode_no_invite_is_needed(app, client):
    response = await sign_up(client, ACCOUNT)

    assert response.status_code == 200 and response.json()["data"]["user"]["is_new"] is True


async def test_a_new_learner_needs_an_invite(app, client):
    beta_on(app)
    granted = await invite(app)

    asked = await sign_up(client, ACCOUNT)
    created = await sign_up(client, ACCOUNT, invite_code=granted.code.lower())

    assert asked.status_code == 403 and error(asked) == "invite_required"
    assert created.status_code == 200 and created.json()["data"]["user"]["is_new"] is True
    assert await uses_of(app, granted.code) == 1
    async with app.state.sessionmaker() as session:
        link = await session.scalar(select(InviteUse))
    assert link.invite_id == granted.id and str(link.user_id) == created.json()["data"]["user"]["id"]


@pytest.mark.parametrize("kind", ["unknown", "malformed", "revoked", "expired", "used_up"])
async def test_a_bad_invite_is_refused_and_a_good_one_still_works(app, client, kind):
    beta_on(app)
    good = await invite(app)
    if kind == "unknown":
        bad = "ZZZZZZZZ"
    elif kind == "malformed":
        bad = "nope!"
    elif kind == "revoked":
        bad = (await invite(app)).code
        async with app.state.sessionmaker() as session:
            row = await session.scalar(select(Invite).where(Invite.code == bad))
            row.revoked_at = app.state.clock()
            await session.commit()
    elif kind == "expired":
        bad = (await expired_invite(app)).code
    else:
        bad = (await invite(app, uses=1)).code
        await sign_up(client, OTHER, invite_code=bad)

    refused = await sign_up(client, ACCOUNT, invite_code=bad)
    then = await sign_up(client, ACCOUNT, invite_code=good.code)

    assert refused.status_code == 403 and error(refused) == "invite_invalid"
    assert then.status_code == 200


async def test_existing_learners_sign_in_without_an_invite(app, client):
    await sign_up(client, ACCOUNT)
    beta_on(app)

    again = await sign_up(client, ACCOUNT)

    assert again.status_code == 200 and again.json()["data"]["user"]["is_new"] is False


async def test_wrong_invite_codes_are_limited_per_address(app, client):
    beta_on(app, invite_wrong_per_ip_per_hour=2)

    statuses = [(await sign_up(client, ACCOUNT, invite_code="ZZZZZZZZ")).status_code for _ in range(3)]

    assert statuses == [403, 403, 429]


async def test_a_one_use_invite_makes_exactly_one_account_in_parallel(app, client):
    beta_on(app)
    granted = await invite(app, uses=1)
    before = await users(app)

    responses = await asyncio.gather(
        *(sign_up(client, account, invite_code=granted.code) for account in (ACCOUNT, OTHER))
    )

    assert sorted(r.status_code for r in responses) == [200, 403]
    assert await users(app) == before + 1 and await uses_of(app, granted.code) == 1


def apple_body(nonce="n-1", sub="000123.abc", invite_code=None):
    signed = token(APPLE.issuers[0], APPLE_ID, sub=sub, nonce=hashlib.sha256(nonce.encode()).hexdigest())
    body = {"provider": "apple", "id_token": signed, "nonce": nonce}
    return {**body, "invite_code": invite_code} if invite_code else body


@pytest.fixture
def apple(app, clock):
    clock.now = datetime.now(UTC)  # provider tokens carry real issue times
    app.state.social_verifier = SocialVerifier(
        httpx.AsyncClient(transport=jwks_transport()),
        apple_client_ids=(APPLE_ID,),
        google_client_ids=(),
        clock=clock,
    )


async def test_apple_sign_up_needs_an_invite_too_and_returning_learners_do_not(app, client, apple):
    beta_on(app)
    granted = await invite(app)

    asked = await client.post("/v1/auth/social", json=apple_body())
    created = await client.post("/v1/auth/social", json=apple_body(invite_code=granted.code))
    returning = await client.post("/v1/auth/social", json=apple_body())
    wrong = await client.post("/v1/auth/social", json=apple_body(sub="other", invite_code="ZZZZZZZZ"))

    assert asked.status_code == 403 and error(asked) == "invite_required"
    assert created.status_code == 200 and created.json()["data"]["user"]["is_new"] is True
    assert returning.status_code == 200 and returning.json()["data"]["user"]["is_new"] is False
    assert wrong.status_code == 403 and error(wrong) == "invite_invalid"
    assert await uses_of(app, granted.code) == 1
