import asyncio
import uuid

import pytest

from app.modules.mission.coach import ScriptedDana
from app.modules.mission.session import ActiveSessions, MissionDeps, MissionSession, SessionRefused
from app.modules.speech.ports import SttUnavailable, Transcript
from tests.mission.fakes import FakeStt, FakeTransport, FakeTts, en

USER = uuid.uuid4()


async def allow(token):
    if token == "good":
        return USER
    raise SessionRefused("token_invalid", 4401)


def make(script, authorize=allow, tts=None, limiter=None, idle_timeout_s=1.0):
    transport = FakeTransport()
    stt = FakeStt(script)
    deps = MissionDeps(
        stt=stt,
        reply=ScriptedDana(chunk_delay_s=0),
        tts=tts or FakeTts(),
        authorize=authorize,
        limiter=limiter or ActiveSessions(per_user=2),
        auth_timeout_s=0.2,
        idle_timeout_s=idle_timeout_s,
        tts_timeout_s=0.2,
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
    transport, stt, session = make(
        [en("Hello! I would like plov and tea"), en("For my friend pasta please"), en("Can I have the bill")]
    )
    transport.put({"type": "auth", "access_token": "good"})
    transport.put({"type": "start", "mission": "a1-cafe"})
    for _ in range(3):
        speak_turn(transport)
    transport.put(None)

    await run_until_closed(session, transport)

    mission = transport.of_type("mission")[0]
    assert mission["id"] == "a1-cafe" and len(mission["points"]) == 4
    assert transport.of_type("dana")[0]["turn"] == 0
    heard = transport.of_type("heard")
    assert [h["text"] for h in heard] == [
        "Hello! I would like plov and tea",
        "For my friend pasta please",
        "Can I have the bill",
    ]
    assert transport.of_type("partial")
    assert len(stt.stream.received) == 3 * 3 * 3200
    timings = transport.of_type("timing")
    assert len(timings) == 3
    assert {"stt_final_ms", "reply_first_ms", "reply_done_ms", "tts_ms", "total_ms"} <= set(timings[0])
    end = transport.of_type("mission_end")[0]
    assert set(end["points_covered"]) == {"greet", "order_self", "order_friend", "bill"}
    assert stt.stream.closed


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
    transport, stt, session = make([en("Hello")])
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
    transport, stt, session = make([en("Hello")])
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
    transport, _, session = make([en("Hello")])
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
    held = [limiter.acquire(USER), limiter.acquire(USER)]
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

    assert limiter.acquire(USER) is True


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
    transport, _, session = make([en("Hello! I would like tea"), en("um")])
    transport.put({"type": "auth", "access_token": "good"})
    transport.put({"type": "start", "mission": "a1-cafe"})
    speak_turn(transport)
    speak_turn(transport)
    transport.put(None)

    await run_until_closed(session, transport)

    first, second = transport.of_type("heard")
    assert first["covered"] == ["greet", "order_self"] and first["next_point"] == "order_friend"
    assert second["covered"] == ["greet", "order_self"] and second["next_point"] == "order_friend"
    assert transport.of_type("mission")[0]["next_point"] == "greet"
