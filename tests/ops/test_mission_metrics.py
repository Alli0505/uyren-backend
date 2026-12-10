import uuid

from fakeredis import FakeAsyncRedis
from starlette.testclient import TestClient

from app.main import create_app
from app.modules.mission.coach import ScriptedDana
from app.modules.mission.script import script_from_task
from app.modules.mission.session import SessionRefused
from tests.content.fixtures import task
from tests.mission.fakes import FakeCatalog, FakeRecorder, FakeStt, FakeTts, en
from tests.ops.helpers import value

CAFE = script_from_task(task("S-A1-PL-01"), ref="a1-cafe")
ANSWERS = ["Hello, I would like tea", "I would like plov and green tea", "Can I have the bill please"]


def mission_app(settings, stt):
    app = create_app(settings, redis=FakeAsyncRedis(decode_responses=True))
    app.state.stt = stt
    app.state.tts = FakeTts()
    app.state.reply_model = ScriptedDana(chunk_delay_s=0)

    async def authorize(token):
        if token == "good":
            return uuid.uuid4()
        raise SessionRefused("token_expired", 4401)

    app.state.mission_authorizer = authorize
    app.state.mission_catalog = FakeCatalog({"a1-cafe": CAFE})
    app.state.mission_recorder = FakeRecorder()
    app.state.mission_quota = None  # these test metrics, not what a learner may start
    return app


def read_until(ws, kind):
    while True:
        message = ws.receive()
        if message.get("text") and f'"type": "{kind}"' in message["text"]:
            return message["text"]


def test_a_finished_mission_is_counted_and_its_turns_timed(_schema, settings):
    app = mission_app(settings, FakeStt([en(a) for a in ANSWERS]))

    with TestClient(app) as http:
        with http.websocket_connect("/v1/missions/ws") as ws:
            ws.send_json({"type": "auth", "access_token": "good"})
            ws.send_json({"type": "start", "mission": "a1-cafe"})
            read_until(ws, "dana_audio")
            during = http.get("/metrics").text
            for _ in ANSWERS:
                ws.send_json({"type": "turn_start"})
                ws.send_bytes(b"\x00" * 3200)
                ws.send_json({"type": "turn_end"})
                read_until(ws, "timing")
            read_until(ws, "mission_end")
        text = http.get("/metrics").text

    assert value(during, "uyren_mission_sockets_active") == 1
    assert value(text, "uyren_mission_sockets_active") == 0
    assert value(text, "uyren_missions_started_total") == 1
    assert value(text, "uyren_missions_finished_total") == 1
    for stage in ("stt", "reply", "total"):
        assert value(text, "uyren_mission_turn_seconds_count", stage=stage) == len(ANSWERS)


def test_refusals_are_counted_by_code_and_token_refusals_as_auth_failures(_schema, settings):
    app = mission_app(settings, FakeStt([]))

    with TestClient(app) as http:
        for first in ({"type": "hello"}, {"type": "auth", "access_token": "old"}):
            with http.websocket_connect("/v1/missions/ws") as ws:
                ws.send_json(first)
                assert ws.receive_json()["type"] == "error"
        text = http.get("/metrics").text

    assert value(text, "uyren_mission_socket_refusals_total", code="auth_required") == 1
    assert value(text, "uyren_mission_socket_refusals_total", code="token_expired") == 1
    # an expired token is normal (the app refreshes it), so it is not an auth failure
    assert value(text, "uyren_auth_failures_total", reason="token_expired") is None
    assert value(text, "uyren_auth_failures_total", reason="auth_required") is None
    assert value(text, "uyren_mission_sockets_active") == 0
    assert value(text, "uyren_missions_started_total") == 0


def test_a_speech_failure_is_counted(_schema, settings):
    app = create_app(
        settings, redis=FakeAsyncRedis(decode_responses=True)
    )  # no Soniox key: every turn is stt_unavailable

    async def authorize(token):
        return uuid.uuid4()

    app.state.mission_authorizer = authorize
    app.state.mission_catalog = FakeCatalog({"a1-cafe": CAFE})
    app.state.mission_recorder = FakeRecorder()
    app.state.mission_quota = None  # these test metrics, not what a learner may start
    app.state.tts = FakeTts()

    with TestClient(app) as http:
        with http.websocket_connect("/v1/missions/ws") as ws:
            ws.send_json({"type": "auth", "access_token": "x"})
            ws.send_json({"type": "start", "mission": "a1-cafe"})
            read_until(ws, "dana_audio")
            ws.receive_bytes()
            ws.send_json({"type": "turn_start"})
            assert ws.receive_json()["code"] == "stt_unavailable"
        text = http.get("/metrics").text

    assert value(text, "uyren_mission_stt_failures_total") == 1
