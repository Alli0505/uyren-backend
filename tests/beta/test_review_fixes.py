"""Regression tests from the beta review (docs/beta-v1.md)."""

import asyncio
import csv
import hashlib
import io
import uuid
from datetime import UTC, date, datetime

import httpx
import pytest
from redis.exceptions import ConnectionError as RedisConnectionError
from sqlalchemy import select

from app.modules.beta.invites import normalize_code
from app.modules.beta.models import Feedback, Invite
from app.modules.identity import service as identity_service
from app.modules.identity.models import User
from app.modules.identity.otp import OtpService
from app.modules.identity.service import AuthService
from app.modules.identity.social import APPLE, SocialVerifier
from scripts.beta import export_feedback, parse_args
from tests.assessment.helpers import signed_in
from tests.beta.helpers import beta_on, invite, request_code, verify
from tests.identity.social_keys import jwks_transport, token

PHONE = "+77011234567"
NEW = "+77017654321"
APPLE_ID = "kz.uyren.uyren"
GOOGLE_ID = "123-abc.apps.googleusercontent.com"
BODY = {"text": "fine", "rating": 4, "screen": "/me", "app_version": "1.0.0+7", "platform": "ios"}


def error(response) -> str:
    return response.json()["error"]["code"]


def wrong(code: str) -> str:
    return "000000" if code != "000000" else "111111"


async def uses_of(app, code) -> int:
    async with app.state.sessionmaker() as session:
        return await session.scalar(select(Invite.uses).where(Invite.code == code))


# 1. No phone-existence oracle


async def test_a_wrong_or_missing_code_answers_the_same_for_known_and_unknown_numbers(app, client, sender):
    await verify(client, PHONE, await request_code(client, sender, PHONE))  # PHONE now has an account
    beta_on(app)

    no_code = [error(await verify(client, phone, "123456")) for phone in (PHONE, NEW)]
    for phone in (PHONE, NEW):
        await app.state.redis.delete(f"otp:cooldown:login:{phone}")
    codes = {phone: await request_code(client, sender, phone) for phone in (PHONE, NEW)}
    bad = [error(await verify(client, phone, wrong(code))) for phone, code in codes.items()]

    assert no_code == ["otp_expired", "otp_expired"]
    assert bad == ["otp_invalid", "otp_invalid"]


async def test_wrong_codes_for_a_new_number_still_use_up_the_codes_attempts(app, client, sender):
    beta_on(app)
    code = await request_code(client, sender, NEW)

    answers = [error(await verify(client, NEW, wrong(code))) for _ in range(5)]
    late = await verify(client, NEW, code)

    assert answers[-1] == "otp_locked" and error(late) == "otp_expired"


async def test_the_invite_answer_does_not_use_the_sign_in_code_or_its_attempts(app, client, sender):
    beta_on(app)
    granted = await invite(app)
    code = await request_code(client, sender, NEW)
    for _ in range(6):  # more than the code's 5 attempts
        assert error(await verify(client, NEW, code)) == "invite_required"

    assert (await verify(client, NEW, code, invite_code=granted.code)).status_code == 200


# 2. Shared addresses (CGNAT)


async def test_wrong_invite_codes_are_counted_per_slash_24(app, client, sender):
    beta_on(app)
    gate = identity_service.InviteGate(app.state.redis, app.state.settings)

    assert gate._wrong_key("5.6.7.8") == gate._wrong_key("5.6.7.99") == "rl:invite_wrong:net:5.6.7.0/24"


async def test_an_invite_required_answer_does_not_use_the_verify_budget(app, client, sender):
    beta_on(app, otp_verify_per_ip_per_hour=1)
    granted = await invite(app)
    code = await request_code(client, sender, NEW)

    asked = await verify(client, NEW, code)
    created = await verify(client, NEW, code, invite_code=granted.code)

    assert error(asked) == "invite_required" and created.status_code == 200


# 7. The account appears between the gate and the code check


async def test_an_account_made_meanwhile_gives_the_invite_use_back(app, client, sender, monkeypatch):
    beta_on(app)
    granted = await invite(app)
    code = await request_code(client, sender, NEW)
    real_verify = OtpService.verify

    async def verify_while_another_request_signs_up(self, phone, code, purpose, ip="unknown"):
        async with app.state.sessionmaker() as session:
            session.add(User(phone=phone))
            await session.commit()
        await real_verify(self, phone, code, purpose, ip=ip)

    monkeypatch.setattr(OtpService, "verify", verify_while_another_request_signs_up)
    response = await verify(client, NEW, code, invite_code=granted.code)

    assert response.status_code == 200 and response.json()["data"]["user"]["is_new"] is False
    assert await uses_of(app, granted.code) == 0


# 8. Redis down while checking an invite


async def test_redis_down_at_the_invite_gate_is_a_clear_503(app, client, sender, monkeypatch):
    beta_on(app)
    granted = await invite(app)
    code = await request_code(client, sender, NEW)

    async def down(*_args, **_kwargs):
        raise RedisConnectionError("Redis is down")

    async def cap_passes(self, ip):
        return None

    monkeypatch.setattr(OtpService, "check_new_account", cap_passes)
    monkeypatch.setattr(app.state.redis, "get", down)  # Redis fails right at the invite gate
    response = await verify(client, NEW, code, invite_code=granted.code)

    assert response.status_code == 503 and error(response) == "signup_unavailable"


# Gaps the reviewer listed


async def test_a_new_account_cap_refusal_takes_no_invite_use(app, client, sender):
    beta_on(app, new_accounts_per_ip_per_day=0)
    granted = await invite(app)
    code = await request_code(client, sender, NEW)

    response = await verify(client, NEW, code, invite_code=granted.code)

    assert response.status_code == 429 and await uses_of(app, granted.code) == 0


async def test_codes_are_accepted_with_dashes_spaces_and_any_case(app, client, sender):
    beta_on(app)
    granted = await invite(app)
    typed = f"{granted.code[:2].lower()}-{granted.code[2:4].lower()} {granted.code[4:]}"
    code = await request_code(client, sender, NEW)

    assert normalize_code("ab-cd ef12") == "ABCDEF12"
    assert (await verify(client, NEW, code, invite_code=typed)).status_code == 200


async def test_a_deleted_phone_learner_needs_an_invite_to_come_back(app, client, sender, clock):
    user_id, _ = await signed_in(client, sender, NEW)
    async with app.state.sessionmaker() as session:
        (await session.get(User, user_id)).deleted_at = clock()
        await session.commit()
    beta_on(app)
    await app.state.redis.delete(f"otp:cooldown:login:{NEW}")

    response = await verify(client, NEW, await request_code(client, sender, NEW))

    assert error(response) == "invite_required"


def apple_body(sub="000123.abc", invite_code=None, nonce="n-1"):
    signed = token(APPLE.issuers[0], APPLE_ID, sub=sub, nonce=hashlib.sha256(nonce.encode()).hexdigest())
    body = {"provider": "apple", "id_token": signed, "nonce": nonce}
    return {**body, "invite_code": invite_code} if invite_code else body


def google_body(sub="1098", invite_code=None):
    body = {"provider": "google", "id_token": token("https://accounts.google.com", GOOGLE_ID, sub=sub)}
    return {**body, "invite_code": invite_code} if invite_code else body


@pytest.fixture
def social(app, clock):
    clock.now = datetime.now(UTC)
    app.state.social_verifier = SocialVerifier(
        httpx.AsyncClient(transport=jwks_transport()),
        apple_client_ids=(APPLE_ID,),
        google_client_ids=(GOOGLE_ID,),
        clock=clock,
    )


async def test_google_sign_up_needs_an_invite(app, client, social):
    beta_on(app)
    granted = await invite(app)

    asked = await client.post("/v1/auth/social", json=google_body())
    created = await client.post("/v1/auth/social", json=google_body(invite_code=granted.code))

    assert error(asked) == "invite_required"
    assert created.status_code == 200 and created.json()["data"]["user"]["is_new"] is True


async def test_a_deleted_apple_learner_needs_an_invite_to_come_back(app, client, social, clock):
    first = (await client.post("/v1/auth/social", json=apple_body())).json()["data"]
    async with app.state.sessionmaker() as session:
        (await session.get(User, uuid.UUID(first["user"]["id"]))).deleted_at = clock()
        await session.commit()
    beta_on(app)

    response = await client.post("/v1/auth/social", json=apple_body())

    assert error(response) == "invite_required"


async def test_an_invite_code_is_ignored_for_an_existing_apple_learner(app, client, social):
    await client.post("/v1/auth/social", json=apple_body())
    beta_on(app)

    response = await client.post("/v1/auth/social", json=apple_body(invite_code="ZZZZZZZZ"))

    assert response.status_code == 200 and response.json()["data"]["user"]["is_new"] is False


async def test_the_social_sign_up_race_gives_the_invite_use_back(app, client, social, monkeypatch):
    await client.post("/v1/auth/social", json=apple_body())  # the identity exists …
    beta_on(app)
    granted = await invite(app)
    real = AuthService._live_identity
    calls = {"n": 0}

    async def not_seen_the_first_time(self, provider, subject):
        calls["n"] += 1
        return None if calls["n"] == 1 else await real(self, provider, subject)  # … but was not seen yet

    monkeypatch.setattr(AuthService, "_live_identity", not_seen_the_first_time)
    response = await client.post("/v1/auth/social", json=apple_body(invite_code=granted.code))

    assert response.status_code == 200 and response.json()["data"]["user"]["is_new"] is False
    assert await uses_of(app, granted.code) == 0


# 3, 4, 5, 6, 9, 10: feedback and the CLI


async def test_the_export_defuses_spreadsheet_formulas(app, client, sender):
    _, headers = await signed_in(client, sender)
    for text in ("=HYPERLINK(1)", "+1", "-1", "@SUM(A1)", "fine"):
        await client.post("/v1/feedback", json={**BODY, "text": text}, headers=headers)
    await client.post("/v1/feedback", json={**BODY, "screen": "=evil"}, headers=headers)
    out = io.StringIO()

    await export_feedback(app.state.sessionmaker, date(2026, 11, 18), out)

    rows = list(csv.DictReader(io.StringIO(out.getvalue())))
    texts = {r["text"] for r in rows}
    assert {"'=HYPERLINK(1)", "'+1", "'-1", "'@SUM(A1)", "fine"} <= texts
    assert any(r["screen"] == "'=evil" for r in rows)


def test_tab_and_carriage_return_starts_are_defused_too():
    from scripts.beta import _cell

    assert _cell("\tx") == "'\tx" and _cell("\rx") == "'\rx" and _cell(4) == 4 and _cell("ok") == "ok"


@pytest.mark.parametrize("field", ["text", "screen", "app_version"])
async def test_nul_characters_are_refused_not_a_500(app, client, sender, field):
    _, headers = await signed_in(client, sender)

    response = await client.post("/v1/feedback", json={**BODY, field: "a\x00b"}, headers=headers)

    assert response.status_code == 422 and error(response) == "validation_error"


async def test_a_blank_screen_is_refused(client, sender):
    _, headers = await signed_in(client, sender)

    response = await client.post("/v1/feedback", json={**BODY, "screen": "   "}, headers=headers)

    assert response.status_code == 422


async def test_refused_feedback_uses_no_daily_slot(app, client, sender):
    _, headers = await signed_in(client, sender)
    app.state.settings = app.state.settings.model_copy(update={"feedback_per_user_per_day": 1})
    await client.post("/v1/feedback", json={**BODY, "rating": 9}, headers=headers)
    await client.post("/v1/feedback", json={**BODY, "run_id": str(uuid.uuid4())}, headers=headers)

    first = await client.post("/v1/feedback", json=BODY, headers=headers)
    second = await client.post("/v1/feedback", json=BODY, headers=headers)

    assert (first.status_code, second.status_code) == (201, 429)


async def test_the_export_leaves_out_deleted_learners(app, client, sender, clock):
    user_id, headers = await signed_in(client, sender)
    await client.post("/v1/feedback", json=BODY, headers=headers)
    async with app.state.sessionmaker() as session:
        (await session.get(User, user_id)).deleted_at = clock()
        await session.commit()

    assert await export_feedback(app.state.sessionmaker, date(2026, 11, 18), io.StringIO()) == 0
    async with app.state.sessionmaker() as session:
        assert len((await session.scalars(select(Feedback))).all()) == 1  # still there until the purge


@pytest.mark.parametrize(
    "argv",
    [
        ["invite", "create", "--uses", "10001", "--days", "30"],
        ["invite", "create", "--uses", "5", "--days", "366"],
        ["invite", "create", "--uses", "5", "--days", "30", "--note", "n" * 201],
    ],
)
def test_the_cli_bounds_its_arguments(argv):
    with pytest.raises(SystemExit):
        parse_args(argv)


async def test_parallel_feedback_respects_the_daily_limit_eventually(app, client, sender):
    _, headers = await signed_in(client, sender)
    app.state.settings = app.state.settings.model_copy(update={"feedback_per_user_per_day": 2})

    await asyncio.gather(*(client.post("/v1/feedback", json=BODY, headers=headers) for _ in range(2)))
    late = await client.post("/v1/feedback", json=BODY, headers=headers)

    assert late.status_code == 429


async def test_feedback_is_accepted_when_redis_is_down(app, client, sender, monkeypatch):
    _, headers = await signed_in(client, sender)

    async def down(*_args, **_kwargs):
        raise RedisConnectionError("Redis is down")

    monkeypatch.setattr(app.state.redis, "get", down)
    monkeypatch.setattr(app.state.redis, "register_script", lambda _s: down)

    response = await client.post("/v1/feedback", json=BODY, headers=headers)

    assert response.status_code == 201
