"""APNs sender against a mocked HTTP transport (docs/reminders-v1.md)."""

import json
from datetime import UTC, datetime

import httpx
import jwt
import pytest

from app.modules.reminders.apns import ApnsSender
from app.modules.reminders.push import PushMessage, PushResult
from tests.conftest import MovableClock
from tests.reminders.keys import ec_key, p8_pem, rsa_pem

MESSAGE = PushMessage(title="Uyren", body="Сәлем", data={"kind": "daily", "route": "/home/today"})


class Apple:
    """Answers each request with the next scripted response (200 by default) and keeps the requests."""

    def __init__(self, *responses: httpx.Response) -> None:
        self.responses = list(responses)
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self.responses.pop(0) if self.responses else httpx.Response(200)


def sender(apple, clock=None, sandbox=False) -> ApnsSender:
    return ApnsSender(
        key_id="KEY123",
        team_id="TEAM456",
        key=p8_pem(),
        topic="kz.uyren.app",
        sandbox=sandbox,
        client=httpx.AsyncClient(transport=httpx.MockTransport(apple)),
        clock=clock or MovableClock(datetime(2026, 11, 19, 9, 0, tzinfo=UTC)),
    )


def bearer(request: httpx.Request) -> str:
    scheme, _, token = request.headers["authorization"].partition(" ")
    assert scheme == "bearer"
    return token


async def test_a_reminder_is_sent_with_a_signed_token():
    apple = Apple()
    clock = MovableClock(datetime(2026, 11, 19, 9, 0, tzinfo=UTC))

    result = await sender(apple, clock).send("abc123", MESSAGE)

    assert result is PushResult.SENT
    [request] = apple.requests
    assert request.method == "POST" and str(request.url) == "https://api.push.apple.com/3/device/abc123"
    assert request.headers["apns-topic"] == "kz.uyren.app"
    assert request.headers["apns-push-type"] == "alert" and request.headers["apns-priority"] == "10"
    # A phone that is off for more than two hours never gets a stale reminder.
    assert request.headers["apns-expiration"] == str(int(clock().timestamp()) + 2 * 60 * 60)
    assert json.loads(request.content) == {
        "aps": {"alert": {"title": "Uyren", "body": "Сәлем"}, "sound": "default"},
        "kind": "daily",
        "route": "/home/today",
    }
    token = bearer(request)
    assert jwt.get_unverified_header(token) == {"alg": "ES256", "kid": "KEY123", "typ": "JWT"}
    claims = jwt.decode(token, ec_key().public_key(), algorithms=["ES256"], options={"verify_iat": False})
    assert claims == {"iss": "TEAM456", "iat": int(clock().timestamp())}


async def test_development_builds_use_the_sandbox():
    apple = Apple()

    await sender(apple, sandbox=True).send("abc", MESSAGE)

    assert apple.requests[0].url.host == "api.sandbox.push.apple.com"


async def test_the_token_is_reused_for_50_minutes_then_renewed():
    apple = Apple()
    clock = MovableClock(datetime(2026, 11, 19, 9, 0, tzinfo=UTC))
    apns = sender(apple, clock)

    await apns.send("a", MESSAGE)
    clock.advance(minutes=49)
    await apns.send("b", MESSAGE)
    clock.advance(minutes=2)
    await apns.send("c", MESSAGE)

    first, second, third = (bearer(r) for r in apple.requests)
    assert first == second and third != first


@pytest.mark.parametrize(
    ("status", "reason", "expected"),
    [
        (400, "BadDeviceToken", PushResult.INVALID),
        (410, "Unregistered", PushResult.INVALID),
        (400, "PayloadTooLarge", PushResult.FAILED),
        (429, "TooManyRequests", PushResult.FAILED),
        (500, "InternalServerError", PushResult.FAILED),
        (503, None, PushResult.FAILED),
    ],
)
async def test_apple_answers_are_mapped(status, reason, expected):
    body = {"reason": reason} if reason else None
    apple = Apple(httpx.Response(status, json=body) if body else httpx.Response(status, text="down"))

    assert await sender(apple).send("abc", MESSAGE) is expected


async def test_a_refused_provider_token_is_renewed_and_the_send_retried_once():
    apple = Apple(httpx.Response(403, json={"reason": "ExpiredProviderToken"}))

    assert await sender(apple).send("a", MESSAGE) is PushResult.SENT
    first, retry = apple.requests
    assert bearer(first) != bearer(retry) and retry.url.path == "/3/device/a"


async def test_a_second_refusal_is_a_failure():
    refused = httpx.Response(403, json={"reason": "InvalidProviderToken"})
    apple = Apple(refused, httpx.Response(403, json={"reason": "InvalidProviderToken"}))

    assert await sender(apple).send("a", MESSAGE) is PushResult.FAILED
    assert len(apple.requests) == 2


async def test_the_token_is_quoted_in_the_path():
    apple = Apple()

    await sender(apple).send("ab/../cd?x", MESSAGE)

    assert apple.requests[0].url.raw_path == b"/3/device/ab%2F..%2Fcd%3Fx"


async def test_a_network_error_is_a_failure():
    def broken(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no route", request=request)

    assert await sender(broken).send("abc", MESSAGE) is PushResult.FAILED


async def test_a_key_that_is_not_an_ec_private_key_is_refused():
    with pytest.raises(ValueError, match="APNs key"):
        ApnsSender("K", "T", "not a key", "kz.uyren.app", False, httpx.AsyncClient())


async def test_a_key_with_escaped_newlines_is_accepted():
    apple = Apple()
    escaped = p8_pem().replace("\n", "\\n")
    apns = ApnsSender(
        "K", "T", escaped, "kz.uyren.app", False, httpx.AsyncClient(transport=httpx.MockTransport(apple))
    )

    assert await apns.send("abc", MESSAGE) is PushResult.SENT


async def test_an_rsa_key_is_refused_for_apns():
    with pytest.raises(ValueError, match="EC"):
        ApnsSender("K", "T", rsa_pem(), "kz.uyren.app", False, httpx.AsyncClient())
