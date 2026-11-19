"""FCM HTTP v1 sender against a mocked HTTP transport (docs/reminders-v1.md)."""

import json
from datetime import UTC, datetime
from urllib.parse import parse_qs

import httpx
import jwt
import pytest

from app.modules.reminders.fcm import FcmSender
from app.modules.reminders.push import PushMessage, PushResult
from tests.conftest import MovableClock
from tests.reminders.keys import p8_pem, rsa_key, service_account

MESSAGE = PushMessage(title="Uyren", body="Привет", data={"kind": "streak", "route": "/home/today"})
TOKEN_URI = "https://oauth2.example.test/token"
SEND_URL = "https://fcm.googleapis.com/v1/projects/uyren-test/messages:send"


class Google:
    """Hands out numbered access tokens; send answers come from the script (200 by default)."""

    def __init__(self, *send_responses: httpx.Response, token_status: int = 200) -> None:
        self.send_responses = list(send_responses)
        self.token_status = token_status
        self.token_requests: list[httpx.Request] = []
        self.sends: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if str(request.url) == TOKEN_URI:
            self.token_requests.append(request)
            if self.token_status != 200:
                return httpx.Response(self.token_status, json={"error": "invalid_grant"})
            number = len(self.token_requests)
            return httpx.Response(200, json={"access_token": f"at-{number}", "expires_in": 3600})
        self.sends.append(request)
        return self.send_responses.pop(0) if self.send_responses else httpx.Response(200, json={"name": "m"})


def clock() -> MovableClock:
    return MovableClock(datetime(2026, 11, 19, 9, 0, tzinfo=UTC))


def sender(google, at=None, account=None) -> FcmSender:
    return FcmSender(
        account or service_account(),
        client=httpx.AsyncClient(transport=httpx.MockTransport(google)),
        clock=at or clock(),
    )


def error(status: int, code: str, fcm_code: str | None = None, field: str | None = None) -> httpx.Response:
    details: list[dict] = []
    if fcm_code:
        details.append(
            {"@type": "type.googleapis.com/google.firebase.fcm.v1.FcmError", "errorCode": fcm_code}
        )
    if field:
        violation = {"field": field, "description": "bad"}
        details.append({"@type": "type.googleapis.com/google.rpc.BadRequest", "fieldViolations": [violation]})
    body = {"error": {"code": status, "message": "x", "status": code, "details": details}}
    return httpx.Response(status, json=body)


async def test_a_reminder_is_sent_with_an_oauth_token_from_a_signed_assertion():
    google = Google()
    at = clock()

    result = await sender(google, at).send("fcm-token", MESSAGE)

    assert result is PushResult.SENT
    [token_request] = google.token_requests
    form = parse_qs(token_request.content.decode())
    assert form["grant_type"] == ["urn:ietf:params:oauth:grant-type:jwt-bearer"]
    assertion = form["assertion"][0]
    assert jwt.get_unverified_header(assertion)["alg"] == "RS256"
    assert jwt.get_unverified_header(assertion)["kid"] == "kid-1"
    claims = jwt.decode(
        assertion,
        rsa_key().public_key(),
        algorithms=["RS256"],
        audience=TOKEN_URI,
        options={"verify_exp": False},
    )
    now = int(at().timestamp())
    assert claims == {
        "iss": "push@uyren-test.iam.gserviceaccount.com",
        "scope": "https://www.googleapis.com/auth/firebase.messaging",
        "aud": TOKEN_URI,
        "iat": now,
        "exp": now + 3600,
    }
    [send] = google.sends
    assert str(send.url) == SEND_URL and send.headers["authorization"] == "Bearer at-1"
    assert json.loads(send.content) == {
        "message": {
            "token": "fcm-token",
            "notification": {"title": "Uyren", "body": "Привет"},
            "data": {"kind": "streak", "route": "/home/today"},
            "android": {"priority": "high", "ttl": "7200s"},
        }
    }


async def test_the_access_token_is_reused_until_shortly_before_it_expires():
    google = Google()
    at = clock()
    fcm = sender(google, at)

    await fcm.send("a", MESSAGE)
    at.advance(minutes=50)
    await fcm.send("b", MESSAGE)
    at.advance(minutes=9)
    await fcm.send("c", MESSAGE)

    auth = [r.headers["authorization"] for r in google.sends]
    assert auth == ["Bearer at-1", "Bearer at-1", "Bearer at-2"]


@pytest.mark.parametrize(
    ("response", "expected"),
    [
        (error(404, "NOT_FOUND", "UNREGISTERED"), PushResult.INVALID),
        (error(400, "INVALID_ARGUMENT", "INVALID_ARGUMENT", field="message.token"), PushResult.INVALID),
        (error(400, "INVALID_ARGUMENT", field="message.token"), PushResult.INVALID),
        (error(400, "INVALID_ARGUMENT", "INVALID_ARGUMENT"), PushResult.FAILED),
        (error(400, "INVALID_ARGUMENT", field="message.android.ttl"), PushResult.FAILED),
        (error(404, "NOT_FOUND"), PushResult.FAILED),
        (error(429, "RESOURCE_EXHAUSTED", "QUOTA_EXCEEDED"), PushResult.FAILED),
        (error(503, "UNAVAILABLE", "UNAVAILABLE"), PushResult.FAILED),
        (httpx.Response(502, text="<html>bad gateway</html>"), PushResult.FAILED),
    ],
)
async def test_google_answers_are_mapped(response, expected):
    assert await sender(Google(response)).send("abc", MESSAGE) is expected


async def test_a_refused_access_token_is_fetched_again_and_the_send_retried_once():
    google = Google(error(401, "UNAUTHENTICATED"))

    assert await sender(google).send("a", MESSAGE) is PushResult.SENT
    assert [r.headers["authorization"] for r in google.sends] == ["Bearer at-1", "Bearer at-2"]


async def test_a_second_refusal_is_a_failure():
    google = Google(error(401, "UNAUTHENTICATED"), error(401, "UNAUTHENTICATED"))

    assert await sender(google).send("a", MESSAGE) is PushResult.FAILED
    assert len(google.sends) == 2


async def test_a_bad_request_not_about_the_token_is_logged_as_an_error(caplog):
    google = Google(error(400, "INVALID_ARGUMENT", field="message.data"))

    with caplog.at_level("ERROR", logger="uyren.reminders.fcm"):
        assert await sender(google).send("a", MESSAGE) is PushResult.FAILED

    assert "FCM refused" in caplog.text


async def test_a_failed_token_exchange_is_a_failure():
    google = Google(token_status=400)

    assert await sender(google).send("abc", MESSAGE) is PushResult.FAILED
    assert google.sends == []


async def test_a_network_error_is_a_failure():
    def broken(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no route", request=request)

    assert await sender(broken).send("abc", MESSAGE) is PushResult.FAILED


async def test_the_default_token_uri_is_googles():
    google = Google()
    fcm = sender(google, account=service_account(token_uri=None))

    assert fcm.token_uri == "https://oauth2.googleapis.com/token"


@pytest.mark.parametrize(
    "account",
    [
        "not json",
        "[]",
        service_account(project_id=None),
        service_account(client_email=None),
        service_account(private_key="not a key"),
    ],
)
def test_a_broken_service_account_is_refused(account):
    with pytest.raises(ValueError, match="FCM service account"):
        FcmSender(account, client=httpx.AsyncClient())


def test_an_ec_key_is_refused_for_fcm():
    with pytest.raises(ValueError, match="must be RSA"):
        FcmSender(service_account(private_key=p8_pem()), client=httpx.AsyncClient())
