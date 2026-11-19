"""Fixed-window request limits (docs/hardening-v1.md, "Rate limits"): each limited endpoint answers
`rate_limited` (429, Retry-After) once its window is used up."""

import uuid

import pytest

from app.core.ratelimit import network_bucket
from tests.assessment.helpers import signed_in

ID = uuid.UUID(int=1)
# (method, path, setting, authenticated)
LIMITED = [
    ("POST", "/v1/auth/logout", "auth_logout_per_ip_per_minute", False),
    ("POST", "/v1/billing/webhooks/revenuecat", "webhook_per_ip_per_minute", False),
    ("POST", "/v1/consent/accept", "consent_writes_per_user_per_day", True),
    ("POST", "/v1/consent/withdraw", "consent_writes_per_user_per_day", True),
    ("POST", "/v1/consent/guardian/verify", "guardian_per_user_per_hour", True),
    ("POST", "/v1/consent/guardian/resend", "guardian_per_user_per_hour", True),
    ("POST", "/v1/me/delete/request", "deletion_requests_per_user_per_hour", True),
    ("PUT", "/v1/devices", "profile_writes_per_user_per_hour", True),
    ("POST", "/v1/devices/unregister", "profile_writes_per_user_per_hour", True),
    ("PUT", "/v1/reminders", "profile_writes_per_user_per_hour", True),
    ("PUT", "/v1/level", "profile_writes_per_user_per_hour", True),
    ("PUT", "/v1/profile", "profile_writes_per_user_per_hour", True),
    ("POST", f"/v1/mistakes/{ID}/review", "review_writes_per_user_per_hour", True),
    ("POST", f"/v1/detours/{ID}/skip", "review_writes_per_user_per_hour", True),
    ("POST", "/v1/billing/kaspi/orders", "kaspi_orders_per_user_per_hour", True),
    ("GET", f"/v1/runs/{ID}/turns/1/audio", "turn_audio_per_user_per_minute", True),
    ("GET", "/v1/me", "reads_per_user_per_minute", True),
    ("GET", "/v1/path", "reads_per_user_per_minute", True),
    ("GET", "/v1/profile", "reads_per_user_per_minute", True),
    ("GET", "/v1/topics/themes", "reads_per_user_per_minute", True),
    ("GET", "/v1/topics/random", "topics_per_user_per_minute", True),
    ("GET", f"/v1/runs/{ID}/report", "polls_per_user_per_minute", True),
    ("GET", f"/v1/billing/kaspi/orders/{ID}", "polls_per_user_per_minute", True),
]


def limit(app, **values) -> None:
    app.state.settings = app.state.settings.model_copy(update=values)


@pytest.mark.parametrize(("method", "path", "setting", "authenticated"), LIMITED)
async def test_each_limited_endpoint_refuses_once_its_window_is_used(
    app, client, sender, method, path, setting, authenticated
):
    headers = (await signed_in(client, sender))[1] if authenticated else {}
    limit(app, **{setting: 1})

    first = await client.request(method, path, headers=headers, json={})
    second = await client.request(method, path, headers=headers, json={})

    assert first.status_code != 429, first.text
    assert second.status_code == 429, second.text
    assert second.json()["error"]["code"] == "rate_limited"
    assert int(second.headers["Retry-After"]) >= 1


async def test_user_limits_are_per_learner(app, client, sender):
    _, first = await signed_in(client, sender, "+77011111111")
    _, second = await signed_in(client, sender, "+77012222222")
    limit(app, reads_per_user_per_minute=1)

    assert (await client.get("/v1/me", headers=first)).status_code == 200
    assert (await client.get("/v1/me", headers=second)).status_code == 200
    assert (await client.get("/v1/me", headers=first)).status_code == 429


async def test_refresh_is_never_rate_limited(app, client):
    limit(app, auth_logout_per_ip_per_minute=1, reads_per_user_per_minute=1)

    statuses = {
        (await client.post("/v1/auth/refresh", json={"refresh_token": "x" * 43})).status_code
        for _ in range(5)
    }

    assert statuses == {401}


async def test_polled_endpoints_do_not_use_the_general_read_budget(app, client, sender):
    _, headers = await signed_in(client, sender)
    limit(app, reads_per_user_per_minute=1)

    polls = [(await client.get(f"/v1/runs/{ID}/report", headers=headers)).status_code for _ in range(3)]
    read = await client.get("/v1/me", headers=headers)

    assert polls == [404, 404, 404] and read.status_code == 200


async def test_reads_are_not_limited_per_address(app, client, sender):
    _, first = await signed_in(client, sender, "+77011111111")
    _, second = await signed_in(client, sender, "+77012222222")
    limit(app, reads_per_user_per_minute=2)

    statuses = [(await client.get("/v1/me", headers=h)).status_code for h in (first, second, first, second)]

    assert statuses == [200, 200, 200, 200]


async def test_new_accounts_are_limited_per_address_per_day(app, client, sender):
    limit(app, new_accounts_per_ip_per_day=2)
    await signed_in(client, sender, "+77011111111")
    await signed_in(client, sender, "+77012222222")

    phone = "+77013333333"
    await client.post("/v1/auth/otp/request", json={"phone": phone})
    third = await client.post("/v1/auth/otp/verify", json={"phone": phone, "code": sender.last_code(phone)})
    await app.state.redis.delete("otp:cooldown:login:+77011111111")
    await client.post("/v1/auth/otp/request", json={"phone": "+77011111111"})
    again = await client.post(
        "/v1/auth/otp/verify", json={"phone": "+77011111111", "code": sender.last_code("+77011111111")}
    )

    assert third.status_code == 429 and third.json()["error"]["code"] == "rate_limited"
    assert again.status_code == 200  # an existing learner can always sign in


def test_network_buckets():
    assert network_bucket("5.6.7.8") == "5.6.7.0/24"
    assert network_bucket("2001:db8::/64") == "2001:db8::/64"
    assert network_bucket("unknown") == "unknown"
