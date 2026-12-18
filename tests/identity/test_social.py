import hashlib
import time
from datetime import UTC, datetime

import httpx
import pytest

from app.core.errors import AppError
from app.modules.identity import social
from app.modules.identity.social import APPLE, GOOGLE, KEYS_TTL_S, SocialVerifier
from tests.identity.social_keys import OTHER, jwks, jwks_transport, token

APPLE_ID = "kz.uyren.uyren"
GOOGLE_ID = "123-abc.apps.googleusercontent.com"


def verifier(counter=None):
    http = httpx.AsyncClient(transport=jwks_transport(counter))
    return SocialVerifier(http, apple_client_ids=(APPLE_ID,), google_client_ids=(GOOGLE_ID,))


def google_token(**kw):
    return token(GOOGLE.issuers[0], GOOGLE_ID, **kw)


def apple_token(nonce="n-1", **kw):
    return token(APPLE.issuers[0], APPLE_ID, nonce=hashlib.sha256(nonce.encode()).hexdigest(), **kw)


async def test_a_valid_apple_token_gives_its_subject():
    assert await verifier().verify("apple", apple_token(), nonce="n-1") == "000123.abc"


async def test_a_valid_google_token_gives_its_subject():
    google = token("https://accounts.google.com", GOOGLE_ID, sub="1098")

    assert await verifier().verify("google", google) == "1098"


async def test_apple_needs_the_matching_nonce():
    with pytest.raises(AppError):
        await verifier().verify("apple", apple_token(nonce="n-1"), nonce="other")
    with pytest.raises(AppError):
        await verifier().verify("apple", apple_token(nonce="n-1"), nonce=None)


async def test_a_google_token_is_not_an_apple_token():
    with pytest.raises(AppError) as err:
        await verifier().verify("apple", google_token(nonce="n-1"), nonce="n-1")

    assert err.value.code == "social_token_invalid"


@pytest.mark.parametrize(
    "bad",
    [
        lambda: token(GOOGLE.issuers[0], "someone.else"),
        lambda: token("https://evil.example", GOOGLE_ID),
        lambda: google_token(expires_in=-60),
        lambda: google_token(private=OTHER),
        lambda: "not-a-jwt",
    ],
    ids=["wrong audience", "wrong issuer", "expired", "wrong key", "garbage"],
)
async def test_bad_tokens_are_refused(bad):
    with pytest.raises(AppError) as err:
        await verifier().verify("google", bad())

    assert err.value.code == "social_token_invalid" and err.value.status_code == 401


async def test_a_nonce_that_was_sent_must_match():
    with pytest.raises(AppError):
        await verifier().verify("google", google_token(nonce="n-1"), nonce="other")
    assert await verifier().verify("google", google_token(nonce="n-1"), nonce="n-1") == "000123.abc"


async def test_keys_are_cached_and_refetched_only_for_an_unknown_key_id():
    counter = {}
    v = verifier(counter)

    await v.verify("google", google_token())
    await v.verify("google", google_token())
    with pytest.raises(AppError):
        await v.verify("google", google_token(kid="rotated"))

    assert counter == {GOOGLE.jwks_url: 2}


async def test_a_provider_without_client_ids_is_disabled():
    v = SocialVerifier(
        httpx.AsyncClient(transport=jwks_transport()), apple_client_ids=(), google_client_ids=()
    )

    with pytest.raises(AppError) as err:
        await v.verify("google", "x")

    assert err.value.code == "provider_disabled" and err.value.status_code == 404


async def test_unknown_provider_is_refused():
    with pytest.raises(AppError) as err:
        await verifier().verify("facebook", "x")

    assert err.value.code == "provider_disabled"


def test_google_accepts_both_issuer_spellings():
    assert set(GOOGLE.issuers) == {"https://accounts.google.com", "accounts.google.com"}


def real_clock():
    return datetime.now(UTC)


def clocked_verifier():
    http = httpx.AsyncClient(transport=jwks_transport())
    return SocialVerifier(
        http, apple_client_ids=(APPLE_ID,), google_client_ids=(GOOGLE_ID,), clock=real_clock
    )


async def test_a_token_that_just_expired_is_accepted_within_the_leeway():
    assert await verifier().verify("google", google_token(expires_in=-10)) == "000123.abc"


async def test_max_age_refuses_a_token_issued_too_long_ago():
    old = google_token(iat=int(time.time()) - 301)

    with pytest.raises(AppError) as err:
        await clocked_verifier().verify("google", old, max_age_s=300)

    assert err.value.code == "social_token_invalid"


async def test_max_age_accepts_a_fresh_token_and_is_off_by_default():
    fresh = google_token(iat=int(time.time()) - 200)
    hour_old = google_token(iat=int(time.time()) - 3600)

    assert await clocked_verifier().verify("google", fresh, max_age_s=300) == "000123.abc"
    assert await clocked_verifier().verify("google", hour_old) == "000123.abc"


def failing_transport(counter, healthy):
    def handler(request):
        counter["n"] = counter.get("n", 0) + 1
        return httpx.Response(200, json=jwks()) if healthy["ok"] else httpx.Response(503)

    return httpx.MockTransport(handler)


async def test_a_provider_outage_is_not_retried_on_every_request():
    counter, healthy = {}, {"ok": False}
    v = SocialVerifier(httpx.AsyncClient(transport=failing_transport(counter, healthy)), (), (GOOGLE_ID,))

    for _ in range(3):
        with pytest.raises(AppError):
            await v.verify("google", google_token())

    assert counter["n"] == 1


async def test_stale_keys_keep_working_while_the_provider_is_down(monkeypatch):
    now = {"t": 1000.0}
    monkeypatch.setattr(social.time, "monotonic", lambda: now["t"])
    counter, healthy = {}, {"ok": True}
    v = SocialVerifier(httpx.AsyncClient(transport=failing_transport(counter, healthy)), (), (GOOGLE_ID,))
    await v.verify("google", google_token())
    healthy["ok"] = False
    now["t"] += KEYS_TTL_S + 1

    for _ in range(3):
        assert await v.verify("google", google_token()) == "000123.abc"

    assert counter["n"] == 2  # the first fetch, then one failed refresh


async def test_closing_the_verifier_closes_its_http_client():
    http = httpx.AsyncClient(transport=jwks_transport())
    v = SocialVerifier(http, apple_client_ids=(), google_client_ids=(GOOGLE_ID,))

    await v.aclose()

    assert http.is_closed


async def test_google_can_be_required_to_carry_the_nonce():
    strict = SocialVerifier(
        httpx.AsyncClient(transport=jwks_transport()),
        apple_client_ids=(APPLE_ID,),
        google_client_ids=(GOOGLE_ID,),
        require_google_nonce=True,
    )
    with_nonce = token("https://accounts.google.com", GOOGLE_ID, sub="1098", nonce="g-1")

    with pytest.raises(AppError):
        await strict.verify("google", token("https://accounts.google.com", GOOGLE_ID, sub="1098"))
    with pytest.raises(AppError):
        await strict.verify("google", with_nonce, nonce="other")
    assert await strict.verify("google", with_nonce, nonce="g-1") == "1098"
