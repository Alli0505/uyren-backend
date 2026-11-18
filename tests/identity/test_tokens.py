import uuid

import jwt
import pytest

from app.core.errors import AppError
from app.modules.identity.tokens import AccessTokens, hash_refresh_token, new_refresh_token


@pytest.fixture
def tokens(settings, clock):
    return AccessTokens(settings=settings, clock=clock)


def test_access_token_round_trip(tokens):
    user_id = uuid.uuid4()

    assert tokens.decode(tokens.issue(user_id)) == user_id


def test_expired_access_token_is_reported_as_expired(tokens, clock, settings):
    token = tokens.issue(uuid.uuid4())
    clock.advance(seconds=settings.access_token_ttl_s + 1)

    with pytest.raises(AppError) as err:
        tokens.decode(token)
    assert err.value.code == "token_expired"
    assert err.value.status_code == 401


@pytest.mark.parametrize("bad", ["", "abc", "a.b.c"])
def test_garbage_is_token_invalid(tokens, bad):
    with pytest.raises(AppError) as err:
        tokens.decode(bad)
    assert err.value.code == "token_invalid"


def test_token_signed_with_other_secret_is_invalid(tokens, clock):
    forged = jwt.encode(
        {"sub": str(uuid.uuid4()), "iss": "uyren", "typ": "access", "exp": clock().timestamp() + 60},
        "another-secret-of-sufficient-length-0000",
        algorithm="HS256",
    )

    with pytest.raises(AppError) as err:
        tokens.decode(forged)
    assert err.value.code == "token_invalid"


def test_refresh_tokens_are_random_and_hashed():
    first, second = new_refresh_token(), new_refresh_token()

    assert first != second and len(first) >= 40
    assert hash_refresh_token(first) != first
    assert hash_refresh_token(first) == hash_refresh_token(first)
