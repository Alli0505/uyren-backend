"""A Redis outage must not take the API down: capacity limits fail open (logged at most once a minute),
sign-in codes fail closed (docs/hardening-v1.md)."""

import logging
import uuid

import pytest
from httpx import ASGITransport, AsyncClient
from redis.exceptions import ConnectionError as RedisConnectionError
from starlette.testclient import TestClient

from app.core import ratelimit
from app.modules.mission.guards import RedisMissionGuards, RedisSessionSlots
from tests.assessment.helpers import signed_in
from tests.conftest import FakeSender, MovableClock


class BrokenRedis:
    """Every command fails the way redis-py does when the server is gone."""

    def __getattr__(self, name):
        async def fail(*_args, **_kwargs):
            raise RedisConnectionError("Redis is down")

        return fail

    def register_script(self, _script):
        async def fail(*_args, **_kwargs):
            raise RedisConnectionError("Redis is down")

        return fail

    def pipeline(self, *_args, **_kwargs):
        raise RedisConnectionError("Redis is down")

    async def aclose(self) -> None:
        return None


@pytest.fixture(autouse=True)
def fresh_log_throttle():
    ratelimit._last_logged.clear()


async def test_reads_and_profile_writes_go_through_when_redis_is_down(app, client, sender):
    _, headers = await signed_in(client, sender)
    app.state.redis = BrokenRedis()

    me = await client.get("/v1/me", headers=headers)
    reminder = await client.put("/v1/reminders", json={"enabled": True, "hour": 19}, headers=headers)
    report = await client.get(f"/v1/runs/{uuid.uuid4()}/report", headers=headers)

    assert me.status_code == 200 and reminder.status_code == 200 and report.status_code == 404


async def test_sign_in_codes_fail_closed_when_redis_is_down(app):
    app.state.redis = BrokenRedis()
    transport = ASGITransport(app=app, raise_app_exceptions=False)

    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post("/v1/auth/otp/request", json={"phone": "+77011234567"})

    assert response.status_code == 500


async def test_mission_guards_and_slots_let_learners_through(settings):
    guards = RedisMissionGuards(BrokenRedis(), lambda: settings, MovableClock(), hold_s=960)
    slots = RedisSessionSlots(BrokenRedis(), per_user=2, clock=MovableClock(), hold_s=960)
    user = uuid.uuid4()

    assert await guards.connect_allowed(user) and await guards.run_allowed(user)
    assert await guards.acquire_stt("s") and await guards.audio_left_s(user) == float("inf")
    await guards.add_audio(user, 1.0)
    await guards.release_stt("s")
    assert await slots.acquire(user, "s")
    await slots.release(user, "s")


async def test_an_outage_is_logged_at_most_once_a_minute(caplog):
    with caplog.at_level(logging.WARNING, logger="uyren.ratelimit"):
        for _ in range(5):
            await ratelimit.enforce(BrokenRedis(), "rl:reads:user:x", 1, 60, fail_open=True)

    assert len(caplog.records) == 1


async def test_a_fail_closed_limit_raises():
    with pytest.raises(RedisConnectionError):
        await ratelimit.enforce(BrokenRedis(), "rl:otp:x", 1, 60)


def test_the_mission_socket_opens_when_redis_is_down(_schema, settings):
    from app.main import create_app

    app = create_app(settings, sender=FakeSender(), redis=BrokenRedis())

    async def allow(token):
        return uuid.uuid4()

    app.state.mission_authorizer = allow
    with TestClient(app) as http, http.websocket_connect("/v1/missions/ws") as ws:
        ws.send_json({"type": "auth", "access_token": "x"})
        ws.send_json({"type": "start", "mission": "nope"})
        assert ws.receive_json()["code"] == "mission_not_found"  # got past every Redis-backed guard
