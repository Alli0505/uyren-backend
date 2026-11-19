import asyncio
import uuid

import pytest

from app.modules.mission.coach import ScriptedDana
from app.modules.mission.guards import RunLimits
from app.modules.mission.script import script_from_task
from app.modules.mission.session import ActiveSessions, MissionDeps, MissionSession, SessionRefused
from app.modules.speech.ports import SttUnavailable, Transcript
from tests.content.fixtures import task
from tests.mission.fakes import FakeCatalog, FakeRecorder, FakeStt, FakeTransport, FakeTts, en

CAFE = script_from_task(task("S-A1-PL-01", title_en="At the café"), ref="a1-cafe")

USER = uuid.uuid4()


async def allow(token):
    if token == "good":
        return USER
    raise SessionRefused("token_invalid", 4401)


def make(script, authorize=allow, tts=None, limiter=None, idle_timeout_s=1.0, recorder=None, limits=None):
    transport = FakeTransport()
    stt = FakeStt(script)
    deps = MissionDeps(
        stt=stt,
        reply=ScriptedDana(chunk_delay_s=0),
        tts=tts or FakeTts(),
        authorize=authorize,
        limiter=limiter or ActiveSessions(per_user=2),
        catalog=FakeCatalog({"a1-cafe": CAFE}),
        recorder=recorder or FakeRecorder(),
        auth_timeout_s=0.2,
        idle_timeout_s=idle_timeout_s,
        tts_timeout_s=0.2,
        limits=limits or RunLimits(),
    )
    return transport, stt, MissionSession(transport, deps)


def speak_turn(transport, frames=3):
    transport.put({"type": "turn_start"})
    for _ in range(frames):
        transport.put(b"\x00" * 3200)
    transport.put({"type": "turn_end"})


async def run_until_closed(session, transport):
    await asyncio.wait_for(session.run(), 2)


async def test_full_mission_happy_path():
    recorder = FakeRecorder()
    transport, stt, session = make(
        [
            en("Hello, nice to meet you"),
            en("I would like plov and green tea"),
            en("Can I have the bill please"),
        ],
        recorder=recorder,
    )
    transport.put({"type": "auth", "access_token": "good"})
    transport.put({"type": "start", "mission": "a1-cafe"})
    for _ in range(3):
        speak_turn(transport)
    transport.put(None)

    await run_until_closed(session, transport)

    mission = transport.of_type("mission")[0]
    assert mission["id"] == "a1-cafe" and mission["task_id"] == "S-A1-PL-01"
    assert [p["goal"] for p in mission["points"]][0] == "say hello"
    assert mission["card"]["lines"][0].startswith("MAIN DISHES") and mission["card"]["format"] == "list"
    assert mission["instruction_kk"].startswith("Дананың") and mission["type_name_kk"] == "Қалада: жағдаят"
    assert transport.of_type("dana")[0]["text"].startswith("At the café.")
    assert [h["covered"] for h in transport.of_type("heard")] == [["p1"], ["p1", "p2"], ["p1", "p2", "p3"]]
    assert transport.of_type("partial")
    assert len(stt.stream.received) == 3 * 3 * 3200
    assert len(transport.of_type("timing")) == 3
    assert transport.of_type("mission_end")[0]["points_covered"] == ["p1", "p2", "p3"]
    assert stt.stream.closed
    assert recorder.started[0][1] == "S-A1-PL-01"
    assert recorder.finished == [(3, ["p1", "p2", "p3"], 3)]


async def test_every_dana_line_is_followed_by_its_audio():
    transport, _, session = make([en("Hello, I'd like tea")])
    transport.put({"type": "auth", "access_token": "good"})
    transport.put({"type": "start", "mission": "a1-cafe"})
    speak_turn(transport)
    transport.put(None)

    await run_until_closed(session, transport)

    audio_headers = [
        i for i, m in enumerate(transport.sent) if isinstance(m, dict) and m.get("type") == "dana_audio"
    ]
    assert len(audio_headers) == 2
    for i in audio_headers:
        assert isinstance(transport.sent[i + 1], bytes)
        assert transport.sent[i]["bytes"] == len(transport.sent[i + 1])


async def test_reply_streams_with_a_final_marker():
    transport, _, session = make([en("Hello")])
    transport.put({"type": "auth", "access_token": "good"})
    transport.put({"type": "start", "mission": "a1-cafe"})
    speak_turn(transport)
    transport.put(None)

    await run_until_closed(session, transport)

    turn1 = [m for m in transport.of_type("dana") if m["turn"] == 1]
    assert len(turn1) > 1
    assert [m["final"] for m in turn1][-1] is True
    assert all(not m["final"] for m in turn1[:-1])
    assert turn1[-1]["text"].startswith(turn1[0]["text"])


async def test_mostly_non_english_turn_is_a_rescue():
    transport, _, session = make([Transcript("мен шай ішкім келеді", {"kk": 1.0})])
    transport.put({"type": "auth", "access_token": "good"})
    transport.put({"type": "start", "mission": "a1-cafe"})
    speak_turn(transport)
    transport.put(None)

    await run_until_closed(session, transport)

    assert transport.of_type("heard")[0]["rescue"] is True


async def test_speech_service_failure_keeps_the_session_and_reopens():
    transport, stt, session = make([SttUnavailable("boom"), en("Hello")])
    transport.put({"type": "auth", "access_token": "good"})
    transport.put({"type": "start", "mission": "a1-cafe"})
    speak_turn(transport)
    speak_turn(transport)
    transport.put(None)

    await run_until_closed(session, transport)

    assert transport.of_type("error")[0]["code"] == "stt_unavailable"
    assert transport.closed_with is None
    assert stt.opened == 2
    assert transport.of_type("heard")[0]["text"] == "Hello"


async def test_turn_end_without_start_is_refused():
    transport, _, session = make([])
    transport.put({"type": "auth", "access_token": "good"})
    transport.put({"type": "start", "mission": "a1-cafe"})
    transport.put({"type": "turn_end"})

    await run_until_closed(session, transport)

    assert transport.of_type("error")[0]["code"] == "turn_not_started"
    assert transport.closed_with == 4409


async def test_audio_outside_a_turn_is_ignored():
    transport, stt, session = make([en("Hello")])
    transport.put({"type": "auth", "access_token": "good"})
    transport.put({"type": "start", "mission": "a1-cafe"})
    transport.put(b"\x00" * 3200)
    speak_turn(transport, frames=1)
    transport.put(None)

    await run_until_closed(session, transport)

    assert len(stt.stream.received) == 3200


async def test_turn_is_cut_at_thirty_seconds():
    transport, stt, session = make([en("Hello")], limits=RunLimits(max_audio_speed=None))
    transport.put({"type": "auth", "access_token": "good"})
    transport.put({"type": "start", "mission": "a1-cafe"})
    transport.put({"type": "turn_start"})
    for _ in range(320):
        transport.put(b"\x00" * 3200)
    transport.put(None)

    await run_until_closed(session, transport)

    assert len(stt.stream.received) == 16000 * 2 * 30
    assert transport.of_type("heard")


@pytest.mark.parametrize(
    ("first", "code", "close"),
    [
        ({"type": "start", "mission": "a1-cafe"}, "auth_required", 4401),
        ({"type": "auth", "access_token": "bad"}, "token_invalid", 4401),
    ],
)
async def test_auth_failures_close_the_socket(first, code, close):
    transport, _, session = make([])
    transport.put(first)

    await run_until_closed(session, transport)

    assert transport.of_type("error")[0]["code"] == code
    assert transport.closed_with == close


async def test_silent_client_times_out_on_auth():
    transport, _, session = make([])

    await run_until_closed(session, transport)

    assert transport.of_type("error")[0]["code"] == "auth_required"


async def test_consent_refusal_is_reported():
    async def no_consent(token):
        raise SessionRefused("consent_required", 4403)

    transport, _, session = make([], authorize=no_consent)
    transport.put({"type": "auth", "access_token": "good"})

    await run_until_closed(session, transport)

    assert transport.of_type("error")[0]["code"] == "consent_required"
    assert transport.closed_with == 4403


async def test_unknown_mission_and_bad_json():
    transport, _, session = make([])
    transport.put({"type": "auth", "access_token": "good"})
    transport.put({"type": "start", "mission": "nope"})
    await run_until_closed(session, transport)
    assert transport.closed_with == 4404

    transport, _, session = make([])
    transport.put({"type": "auth", "access_token": "good"})
    transport.put("{not json")
    await run_until_closed(session, transport)
    assert transport.of_type("error")[0]["code"] == "bad_message"
    assert transport.closed_with == 4400


async def test_turn_start_during_a_turn_does_not_reset_the_length_cap():
    transport, stt, session = make([en("Hello")], limits=RunLimits(max_audio_speed=None))
    transport.put({"type": "auth", "access_token": "good"})
    transport.put({"type": "start", "mission": "a1-cafe"})
    transport.put({"type": "turn_start"})
    for _ in range(290):
        transport.put(b"\x00" * 3200)
    transport.put({"type": "turn_start"})
    for _ in range(50):
        transport.put(b"\x00" * 3200)
    transport.put(None)

    await run_until_closed(session, transport)

    assert len(stt.stream.received) == 16000 * 2 * 30


async def test_learner_stop_after_the_server_ended_the_turn_is_ignored():
    transport, _, session = make([en("Hello")], limits=RunLimits(max_audio_speed=None))
    transport.put({"type": "auth", "access_token": "good"})
    transport.put({"type": "start", "mission": "a1-cafe"})
    transport.put({"type": "turn_start"})
    for _ in range(300):
        transport.put(b"\x00" * 3200)
    transport.put({"type": "turn_end"})
    transport.put(None)

    await run_until_closed(session, transport)

    assert transport.closed_with is None
    assert not transport.of_type("error")


async def test_learner_stop_after_a_speech_failure_is_ignored_and_retry_works():
    transport, stt, session = make([SttUnavailable("open"), en("Hello")])
    transport.put({"type": "auth", "access_token": "good"})
    transport.put({"type": "start", "mission": "a1-cafe"})
    speak_turn(transport)
    speak_turn(transport)
    transport.put(None)

    await run_until_closed(session, transport)

    assert transport.of_type("error")[0]["code"] == "stt_unavailable"
    assert transport.closed_with is None
    assert transport.of_type("heard")[0]["text"] == "Hello"


async def test_slow_voice_is_skipped_but_the_text_reply_still_arrives():
    class SlowTts:
        async def synthesize(self, text):
            await asyncio.sleep(5)
            return b"RIFF"

    transport, _, session = make([en("Hello")], tts=SlowTts())
    transport.put({"type": "auth", "access_token": "good"})
    transport.put({"type": "start", "mission": "a1-cafe"})
    speak_turn(transport)
    transport.put(None)

    await run_until_closed(session, transport)

    assert [m["final"] for m in transport.of_type("dana") if m["turn"] == 1][-1] is True
    assert transport.of_type("timing")[0]["tts_ms"] is None
    assert not transport.of_type("dana_audio")


async def test_idle_socket_is_closed():
    transport, _, session = make([], idle_timeout_s=0.1)
    transport.put({"type": "auth", "access_token": "good"})
    transport.put({"type": "start", "mission": "a1-cafe"})

    await run_until_closed(session, transport)

    assert transport.of_type("error")[0]["code"] == "idle_timeout"
    assert transport.closed_with == 4408


async def test_a_user_can_hold_only_two_mission_sockets():
    limiter = ActiveSessions(per_user=2)
    held = [await limiter.acquire(USER, "a"), await limiter.acquire(USER, "b")]
    transport, _, session = make([], limiter=limiter)
    transport.put({"type": "auth", "access_token": "good"})

    await run_until_closed(session, transport)

    assert all(held)
    assert transport.of_type("error")[0]["code"] == "too_many_sessions"
    assert transport.closed_with == 4429


async def test_session_slot_is_released_when_it_ends():
    limiter = ActiveSessions(per_user=1)
    transport, _, session = make([], limiter=limiter)
    transport.put({"type": "auth", "access_token": "good"})
    transport.put({"type": "start", "mission": "a1-cafe"})
    transport.put(None)

    await run_until_closed(session, transport)

    assert await limiter.acquire(USER, "next") is True


async def test_oversized_text_message_is_refused():
    transport, _, session = make([])
    transport.put({"type": "auth", "access_token": "good"})
    transport.put({"type": "start", "mission": "a1-cafe"})
    transport.put("x" * 70_000)

    await run_until_closed(session, transport)

    assert transport.of_type("error")[0]["code"] == "bad_message"


async def test_unexpected_failure_is_internal_error():
    async def broken(token):
        raise RuntimeError("database down")

    transport, _, session = make([], authorize=broken)
    transport.put({"type": "auth", "access_token": "good"})

    await run_until_closed(session, transport)

    assert transport.of_type("error")[0]["code"] == "internal_error"
    assert transport.closed_with == 4500


async def test_heard_reports_progress_so_the_app_can_underline_the_next_point():
    recorder = FakeRecorder()
    transport, _, session = make([en("Hello, nice to meet you"), en("um")], recorder=recorder)
    transport.put({"type": "auth", "access_token": "good"})
    transport.put({"type": "start", "mission": "a1-cafe"})
    speak_turn(transport)
    speak_turn(transport)
    transport.put(None)

    await run_until_closed(session, transport)

    first, second = transport.of_type("heard")
    assert first["covered"] == ["p1"] and first["next_point"] == "p2"
    assert second["covered"] == ["p1"] and second["next_point"] == "p2"
    assert transport.of_type("mission")[0]["next_point"] == "p1"
    assert "more" in [m for m in transport.of_type("dana") if m["turn"] == 2][-1]["text"]
    assert recorder.finished == []


async def test_a_failing_run_recorder_never_spoils_a_finished_mission():
    class BrokenRecorder(FakeRecorder):
        async def start(self, user_id, script):
            raise RuntimeError("db down")

        async def finish(self, run_id, turns, covered, total):
            raise RuntimeError("db down")

    transport, _, session = make(
        [
            en("Hello, nice to meet you"),
            en("I would like plov and green tea"),
            en("Can I have the bill please"),
        ],
        recorder=BrokenRecorder(),
    )
    transport.put({"type": "auth", "access_token": "good"})
    transport.put({"type": "start", "mission": "a1-cafe"})
    for _ in range(3):
        speak_turn(transport)
    transport.put(None)

    await run_until_closed(session, transport)

    assert transport.of_type("mission_end")
    assert not transport.of_type("error")


async def test_each_turn_is_recorded_with_its_audio_and_mission_end_names_the_run():
    import wave
    from io import BytesIO

    recorder = FakeRecorder()
    transport, _, session = make(
        [en("Hello, nice to meet you"), Transcript("мен шай ішкім келеді", {"kk": 1.0}), en("um")],
        recorder=recorder,
    )
    transport.put({"type": "auth", "access_token": "good"})
    transport.put({"type": "start", "mission": "a1-cafe"})
    speak_turn(transport, frames=5)
    speak_turn(transport, frames=2)
    speak_turn(transport, frames=1)
    transport.put(None)

    await run_until_closed(session, transport)

    records = [r for r, _ in recorder.turns]
    assert [(r.index, r.point_id, r.covered, r.rescue) for r in records] == [
        (1, "p1", True, False),
        (2, "p2", False, True),
        (3, "p2", False, False),
    ]
    assert records[0].text == "Hello, nice to meet you" and records[1].languages == {"kk": 1.0}
    assert records[0].duration_ms == 500
    with wave.open(BytesIO(recorder.turns[0][1])) as w:
        assert (w.getframerate(), w.getnchannels(), w.getsampwidth()) == (16000, 1, 2)
        assert w.getnframes() == 5 * 1600


async def test_mission_end_carries_the_run_id():
    recorder = FakeRecorder()
    transport, _, session = make(
        [
            en("Hello, nice to meet you"),
            en("I would like plov and green tea"),
            en("Can I have the bill please"),
        ],
        recorder=recorder,
    )
    transport.put({"type": "auth", "access_token": "good"})
    transport.put({"type": "start", "mission": "a1-cafe"})
    for _ in range(3):
        speak_turn(transport)
    transport.put(None)

    await run_until_closed(session, transport)

    assert transport.of_type("mission_end")[0]["run_id"] == str(recorder.run_id)


async def test_a_turn_recorder_failure_does_not_stop_the_mission():
    class FlakyRecorder(FakeRecorder):
        async def turn(self, run_id, record, audio):
            raise OSError("disk full")

    transport, _, session = make([en("Hello, nice to meet you")], recorder=FlakyRecorder())
    transport.put({"type": "auth", "access_token": "good"})
    transport.put({"type": "start", "mission": "a1-cafe"})
    speak_turn(transport)
    transport.put(None)

    await run_until_closed(session, transport)

    assert transport.of_type("heard") and not transport.of_type("error")


async def test_a_learner_deleted_before_the_run_starts_is_signed_out():
    from app.modules.mission.runs import AccountClosed

    class ClosedRecorder(FakeRecorder):
        async def start(self, user_id, script):
            raise AccountClosed(user_id)

    transport, _, session = make([], recorder=ClosedRecorder())
    transport.put({"type": "auth", "access_token": "good"})
    transport.put({"type": "start", "mission": "a1-cafe"})

    await run_until_closed(session, transport)

    assert transport.of_type("error")[0]["code"] == "token_invalid"
    assert transport.closed_with == 4401 and not transport.of_type("mission")


async def test_a_learner_deleted_during_the_mission_is_signed_out():
    from app.modules.mission.runs import AccountClosed

    class ClosingRecorder(FakeRecorder):
        async def turn(self, run_id, record, audio):
            raise AccountClosed(run_id)

    transport, _, session = make(
        [en("Hello, nice to meet you"), en("I want plov")], recorder=ClosingRecorder()
    )
    transport.put({"type": "auth", "access_token": "good"})
    transport.put({"type": "start", "mission": "a1-cafe"})
    speak_turn(transport)
    speak_turn(transport)
    transport.put(None)

    await run_until_closed(session, transport)

    assert transport.of_type("error")[0]["code"] == "token_invalid"
    assert transport.closed_with == 4401 and len(transport.of_type("heard")) == 1
