"""Apple's token exchange and revocation, against a scripted Apple (docs/api-v1.md)."""

import hashlib
import logging
import uuid
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from sqlalchemy import select

from app.core.ec_key import load_ec_key
from app.modules.account.purge import APPLE_RETRY_FOR, purge_user
from app.modules.identity.apple_tokens import REVOKE_URL, TOKEN_URL, AppleTokens, build_apple_tokens
from app.modules.identity.models import AuthIdentity, User
from app.modules.identity.social import APPLE, SocialVerifier
from tests.identity.social_keys import jwks_transport, token
from tests.reminders.keys import ec_key, p8_pem

APP_ID = "kz.uyren.uyren"
SUBJECT = "000123.abc"
SECRET = "test-jwt-secret-that-is-long-enough-123"
KEY = {"key_id": "KEY1234567", "team_id": "TEAM456789"}


class Apple:
    """Exchanges any code for the refresh token `refresh-<code>`; `revoke_status` scripts the revocation."""

    def __init__(self, subject=SUBJECT, revoke_status=200, token_status=200, down=False) -> None:
        self.subject, self.revoke_status, self.token_status = subject, revoke_status, token_status
        self.down = down
        self.requests: list[tuple[str, dict[str, str]]] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        form = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
        self.requests.append((str(request.url), form))
        if self.down:
            raise httpx.ConnectError("no route", request=request)
        if str(request.url) == REVOKE_URL:
            ok = self.revoke_status == 200
            return httpx.Response(self.revoke_status, json=None if ok else {"error": "invalid_client"})
        if self.token_status != 200:
            return httpx.Response(self.token_status, json={"error": "invalid_grant"})
        answer = {"id_token": token(APPLE.issuers[0], APP_ID, sub=self.subject)}
        return httpx.Response(200, json={**answer, "refresh_token": f"refresh-{form['code']}"})

    def revoked(self) -> list[str]:
        return [form["token"] for url, form in self.requests if url == REVOKE_URL]


def tokens(apple, secret=SECRET, clock=None) -> AppleTokens:
    http = httpx.AsyncClient(transport=httpx.MockTransport(apple))
    return AppleTokens(
        client_id=APP_ID,
        key=p8_pem(),
        secret=secret,
        http=http,
        clock=clock or (lambda: datetime.now(UTC)),
        **KEY,
    )


async def test_a_code_is_exchanged_with_a_signed_client_secret():
    apple = Apple()

    sealed = await tokens(apple).exchange("one", SUBJECT)

    url, form = apple.requests[0]
    assert url == TOKEN_URL
    assert (form["client_id"], form["grant_type"], form["code"]) == (APP_ID, "authorization_code", "one")
    secret = form["client_secret"]
    claims = jwt.decode(secret, ec_key().public_key(), algorithms=["ES256"], audience=APPLE.issuers[0])
    assert (claims["iss"], claims["sub"]) == (KEY["team_id"], APP_ID)
    assert jwt.get_unverified_header(secret)["kid"] == KEY["key_id"]
    assert sealed and "refresh-one" not in sealed


@pytest.mark.parametrize(
    "apple", [Apple(token_status=400), Apple(down=True), Apple(subject="someone.else")], ids=str
)
async def test_no_token_is_kept_when_apple_refuses_is_down_or_names_someone_else(apple):
    assert await tokens(apple).exchange("one", SUBJECT) is None


async def test_the_real_token_is_revoked():
    apple = Apple()
    sealed = await tokens(apple).exchange("one", SUBJECT)

    assert await tokens(apple).revoke(sealed) is True

    assert apple.revoked() == ["refresh-one"]


async def test_a_refusal_or_an_outage_is_tried_again_and_never_logs_the_token(caplog):
    sealed = await tokens(Apple()).exchange("one", SUBJECT)

    with caplog.at_level(logging.DEBUG):
        assert await tokens(Apple(revoke_status=400)).revoke(sealed) is False
        assert await tokens(Apple(down=True)).revoke(sealed) is False

    assert "invalid_client" in caplog.text and "refresh-one" not in caplog.text


async def test_a_token_from_before_a_secret_change_cannot_block_the_erase():
    apple = Apple()
    sealed = await tokens(apple).exchange("one", SUBJECT)

    assert await tokens(apple, secret="another-secret-" * 3).revoke(sealed) is True
    assert apple.revoked() == []


def test_without_the_whole_key_nothing_is_built(settings, caplog):
    http = httpx.AsyncClient()
    partial = settings.model_copy(update={"apple_client_ids": (APP_ID,), "apple_sign_in_key_id": "KEY"})

    assert build_apple_tokens(settings, http) is None
    assert caplog.text == ""  # Apple sign-in is off: nothing to say
    assert build_apple_tokens(partial, http) is None
    assert "UYREN_APPLE_SIGN_IN_KEY" in caplog.text


def test_the_whole_key_builds_it_and_a_broken_key_stops_the_start(settings):
    values = {
        "apple_client_ids": [APP_ID],
        "apple_sign_in_key_id": KEY["key_id"],
        "apple_sign_in_team_id": KEY["team_id"],
    }
    given = settings.model_dump() | values
    good = type(settings)(_env_file=None, **{**given, "apple_sign_in_key": p8_pem().replace("\n", "\\n")})
    broken = type(settings)(_env_file=None, **{**given, "apple_sign_in_key": "nonsense"})

    assert build_apple_tokens(good, httpx.AsyncClient()) is not None
    with pytest.raises(ValueError, match="UYREN_APPLE_SIGN_IN_KEY"):
        build_apple_tokens(broken, httpx.AsyncClient())


def test_a_key_on_another_curve_is_refused_at_the_start():
    """Signing with it would fail later, inside a sign-in or an erase."""
    other = ec.generate_private_key(ec.SECP384R1()).private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    )
    with pytest.raises(ValueError, match="P-256"):
        load_ec_key(other.decode(), "key")


# Sign-in and deletion through the API.


@pytest.fixture
def apple(app, clock) -> Apple:
    clock.now = datetime.now(UTC)  # provider tokens carry real issue times
    app.state.social_verifier = SocialVerifier(
        httpx.AsyncClient(transport=jwks_transport()), (APP_ID,), (), clock=app.state.clock
    )
    script = Apple()
    app.state.apple_tokens = tokens(script, clock=app.state.clock)
    return script


async def sign_in(client, code: str | None = "one") -> uuid.UUID:
    signed = token(APPLE.issuers[0], APP_ID, nonce=hashlib.sha256(b"n-1").hexdigest())
    body = {"provider": "apple", "id_token": signed, "nonce": "n-1"}
    response = await client.post(
        "/v1/auth/social", json=body | ({"authorization_code": code} if code else {})
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    client.headers["Authorization"] = f"Bearer {data['access_token']}"
    return uuid.UUID(data["user"]["id"])


async def purge(app, user_id) -> None:
    async with app.state.sessionmaker() as session:
        apple_tokens = app.state.apple_tokens
        await purge_user(session, user_id, app.state.audio_store, app.state.clock(), apple=apple_tokens)


async def state(app, user_id) -> tuple[AuthIdentity | None, User]:
    async with app.state.sessionmaker() as session:
        identity = await session.scalar(select(AuthIdentity).where(AuthIdentity.user_id == user_id))
        return identity, await session.get(User, user_id)


async def test_deleting_the_account_ends_the_access_to_apple(app, client, apple):
    user_id = await sign_in(client)
    identity, _ = await state(app, user_id)
    assert identity.apple_token and "refresh" not in identity.apple_token

    await client.post("/v1/me/delete")
    await purge(app, user_id)

    identity, user = await state(app, user_id)
    assert apple.revoked() == ["refresh-one"]
    assert identity is None and user.purged_at is not None


@pytest.mark.parametrize("trouble", ["token_status", "down"])
async def test_a_sign_in_works_without_the_exchange_and_keeps_the_older_token(app, client, apple, trouble):
    user_id = await sign_in(client)
    before, _ = await state(app, user_id)
    setattr(apple, trouble, 400 if trouble == "token_status" else True)

    assert await sign_in(client, code="two") == user_id

    after, _ = await state(app, user_id)
    assert after.apple_token == before.apple_token


async def test_an_app_that_sends_no_code_still_signs_in_and_can_be_deleted(app, client, apple):
    user_id = await sign_in(client, code=None)
    await client.post("/v1/me/delete")

    await purge(app, user_id)

    assert apple.requests == [] and (await state(app, user_id))[1].purged_at is not None


async def test_an_outage_leaves_only_the_apple_link_and_the_next_try_finishes(app, client, apple):
    user_id = await sign_in(client)
    await client.post("/v1/me/delete")
    apple.down = True

    await purge(app, user_id)
    identity, user = await state(app, user_id)
    assert identity is not None and user.purged_at is None  # unpurged: the sweeper queues it again

    apple.down = False
    await purge(app, user_id)
    identity, user = await state(app, user_id)
    assert identity is None and user.purged_at is not None


async def test_the_link_is_erased_when_apple_never_answers(app, client, clock, apple):
    user_id = await sign_in(client)
    await client.post("/v1/me/delete")
    apple.revoke_status = 400
    clock.advance(seconds=(APPLE_RETRY_FOR - timedelta(minutes=1)).total_seconds())
    await purge(app, user_id)
    assert (await state(app, user_id))[0] is not None

    clock.advance(minutes=1)
    await purge(app, user_id)

    identity, user = await state(app, user_id)
    assert identity is None and user.purged_at is not None


async def test_signing_up_again_before_the_erase_keeps_the_access_in_use(app, client, apple):
    old = await sign_in(client)
    await client.post("/v1/me/delete")
    new = await sign_in(client, code=None)

    await purge(app, old)
    assert new != old and apple.revoked() == []

    await client.post("/v1/me/delete")
    await purge(app, new)
    assert apple.revoked() == ["refresh-one"]
