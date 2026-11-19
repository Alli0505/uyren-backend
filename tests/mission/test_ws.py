import uuid

import pytest
from fakeredis import FakeAsyncRedis
from starlette.testclient import TestClient

from app.modules.mission.script import script_from_task
from app.modules.mission.session import SessionRefused
from tests.conftest import FakeSender
from tests.content.fixtures import task
from tests.mission.fakes import FakeCatalog, FakeRecorder, FakeStt, FakeTts, en

CAFE = script_from_task(task("S-A1-PL-01"), ref="a1-cafe")

PHONE = "+77011234567"


async def signed_in(client, sender):
    await client.post("/v1/auth/otp/request", json={"phone": PHONE})
    tokens = (
        await client.post("/v1/auth/otp/verify", json={"phone": PHONE, "code": sender.last_code(PHONE)})
    ).json()["data"]
    return tokens["access_token"]


async def test_authorizer_refuses_without_consent_then_accepts(app, client, sender):
    token = await signed_in(client, sender)
    authorize = app.state.mission_authorizer

    with pytest.raises(SessionRefused) as refused:
        await authorize(token)
    assert refused.value.code == "consent_required" and refused.value.close_code == 4403

    version = (await client.get("/v1/consent/current")).json()["data"]["version"]
    headers = {"Authorization": f"Bearer {token}"}
    await client.post("/v1/consent/accept", headers=headers, json={"version": version, "birth_year": 2000})

    assert isinstance(await authorize(token), uuid.UUID)


async def test_authorizer_rejects_garbage_tokens(app):
    with pytest.raises(SessionRefused) as refused:
        await app.state.mission_authorizer("nope")

    assert refused.value.code == "token_invalid"


def test_socket_route_runs_a_turn_end_to_end(settings):
    from app.main import create_app
    from app.modules.mission.coach import ScriptedDana

    app = create_app(settings, sender=FakeSender(), redis=FakeAsyncRedis(decode_responses=True))
    app.state.stt = FakeStt([en("Hello, I would like tea")])
    app.state.tts = FakeTts()
    app.state.reply_model = ScriptedDana(chunk_delay_s=0)

    async def allow(token):
        return uuid.uuid4()

    app.state.mission_authorizer = allow
    app.state.mission_catalog = FakeCatalog({"a1-cafe": CAFE})
    app.state.mission_recorder = FakeRecorder()

    with TestClient(app).websocket_connect("/v1/missions/ws") as ws:
        ws.send_json({"type": "auth", "access_token": "x"})
        ws.send_json({"type": "start", "mission": "a1-cafe"})
        assert ws.receive_json()["type"] == "mission"
        assert ws.receive_json()["type"] == "dana"
        assert ws.receive_json()["type"] == "dana_audio"
        assert ws.receive_bytes().startswith(b"RIFF")
        ws.send_json({"type": "turn_start"})
        ws.send_bytes(b"\x00" * 3200)
        ws.send_json({"type": "turn_end"})
        kinds = []
        while "timing" not in kinds:
            message = ws.receive()
            kinds.append(
                __import__("json").loads(message["text"])["type"] if message.get("text") else "bytes"
            )
        assert "heard" in kinds and "dana_audio" in kinds and "bytes" in kinds


def test_without_a_soniox_key_the_turn_reports_stt_unavailable(settings):
    from app.main import create_app

    app = create_app(settings, sender=FakeSender(), redis=FakeAsyncRedis(decode_responses=True))

    async def allow(token):
        return uuid.uuid4()

    app.state.mission_authorizer = allow
    app.state.mission_catalog = FakeCatalog({"a1-cafe": CAFE})
    app.state.mission_recorder = FakeRecorder()
    app.state.tts = FakeTts()

    with TestClient(app).websocket_connect("/v1/missions/ws") as ws:
        ws.send_json({"type": "auth", "access_token": "x"})
        ws.send_json({"type": "start", "mission": "a1-cafe"})
        for _ in range(3):
            ws.receive()
        ws.receive_bytes()
        ws.send_json({"type": "turn_start"})
        error = ws.receive_json()

    assert error["code"] == "stt_unavailable"


def test_connects_per_address_are_refused_before_the_handshake(settings):
    from starlette.testclient import WebSocketDenialResponse

    from app.main import create_app

    tight = settings.model_copy(update={"ws_connects_per_ip_per_minute": 1})
    app = create_app(tight, sender=FakeSender(), redis=FakeAsyncRedis(decode_responses=True))

    async def allow(token):
        return uuid.uuid4()

    app.state.mission_authorizer = allow
    with TestClient(app) as client:
        with client.websocket_connect("/v1/missions/ws") as ws:
            ws.send_json({"type": "hello"})
            ws.receive_json()

        with pytest.raises(WebSocketDenialResponse) as denied, client.websocket_connect("/v1/missions/ws"):
            pass

    assert denied.value.status_code == 429
    assert denied.value.json()["error"]["code"] == "rate_limited"
    assert int(denied.value.headers["Retry-After"]) >= 1


def test_the_app_shares_socket_slots_and_guards_through_redis(settings):
    from app.main import create_app
    from app.modules.mission.guards import RedisMissionGuards, RedisSessionSlots

    app = create_app(settings, sender=FakeSender(), redis=FakeAsyncRedis(decode_responses=True))

    assert isinstance(app.state.mission_limiter, RedisSessionSlots)
    assert isinstance(app.state.mission_guards, RedisMissionGuards)
