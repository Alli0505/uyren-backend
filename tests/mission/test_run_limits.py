"""Per-run caps and cross-socket guards on the mission socket (docs/mission-ws-v1.md, "Limits")."""

import asyncio
import uuid
from datetime import timedelta

import pytest
from fakeredis import FakeAsyncRedis

from app.modules.mission.coach import ScriptedDana
from app.modules.mission.guards import (
    ActiveSessions,
    OpenGuards,
    RedisMissionGuards,
    RedisSessionSlots,
    RunLimits,
)
from app.modules.mission.script import script_from_task
from app.modules.mission.session import MissionDeps, MissionSession
from app.modules.speech.fake import FakeStt
from tests.conftest import MovableClock
from tests.content.fixtures import task
from tests.mission.fakes import FakeCatalog, FakeRecorder, FakeTransport, FakeTts

CAFE = script_from_task(task("S-A1-PL-01", title_en="At the café"), ref="a1-cafe")  # 3 points
USER = uuid.uuid4()
FRAME = b"\x00" * 3200  # 0.1 s


async def allow(token):
    return USER


def make(limits=None, guards=None, limiter=None, idle_timeout_s=1.0):
    transport = FakeTransport()
    deps = MissionDeps(
        stt=FakeStt(latency_s=0),
        reply=ScriptedDana(chunk_delay_s=0),
        tts=FakeTts(),
        authorize=allow,
        limiter=limiter or ActiveSessions(per_user=2),
        catalog=FakeCatalog({"a1-cafe": CAFE}),
        recorder=FakeRecorder(),
        idle_timeout_s=idle_timeout_s,
        limits=limits or RunLimits(),
        guards=guards or OpenGuards(),
    )
    transport.put({"type": "auth", "access_token": "good"})
    return transport, MissionSession(transport, deps)


def silent_turn(transport, frames=0):
    """A turn with no audio: the fake STT hears nothing, so no point is covered and the mission goes on."""
    transport.put({"type": "turn_start"})
    for _ in range(frames):
        transport.put(FRAME)
    transport.put({"type": "turn_end"})


async def run(session) -> None:
    await asyncio.wait_for(session.run(), 5)


def refusal(transport):
    errors = transport.of_type("error")
    return (errors[-1]["code"], transport.closed_with) if errors else None


async def test_a_run_gets_three_turns_per_point():
    transport, session = make()
    transport.put({"type": "start", "mission": "a1-cafe"})
    for _ in range(10):
        silent_turn(transport)

    await run(session)

    assert len(transport.of_type("heard")) == 9  # 3 points × 3
    assert refusal(transport) == ("run_limit", 4429)


def test_the_turn_cap_never_exceeds_forty():
    assert RunLimits().turns_for(3) == 9 and RunLimits().turns_for(50) == 40


async def test_total_audio_per_run_is_capped():
    transport, session = make(limits=RunLimits(max_audio_s=0.25, max_audio_speed=None))
    transport.put({"type": "start", "mission": "a1-cafe"})
    transport.put({"type": "turn_start"})
    for _ in range(3):
        transport.put(FRAME)

    await run(session)

    assert refusal(transport) == ("run_limit", 4429)


async def test_one_burst_of_audio_too_fast_drops_only_that_turn():
    transport, session = make(limits=RunLimits(audio_burst_s=0.5))
    transport.put({"type": "start", "mission": "a1-cafe"})
    transport.put({"type": "turn_start"})
    for _ in range(20):  # 2 s of audio at once
        transport.put(FRAME)
    transport.put({"type": "turn_end"})  # the learner's own stop for the dropped turn is ignored
    transport.put(None)

    await run(session)

    assert [e["code"] for e in transport.of_type("error")] == ["audio_too_fast"]
    assert transport.closed_with is None and not transport.of_type("heard")


async def test_audio_too_fast_twice_ends_the_run():
    transport, session = make(limits=RunLimits(audio_burst_s=0.5))
    transport.put({"type": "start", "mission": "a1-cafe"})
    for _ in range(2):
        transport.put({"type": "turn_start"})
        for _ in range(20):
            transport.put(FRAME)
        transport.put({"type": "turn_end"})

    await run(session)

    assert [e["code"] for e in transport.of_type("error")] == ["audio_too_fast", "run_limit"]
    assert transport.closed_with == 4429


def test_pacing_is_cumulative_over_the_run_with_a_burst():
    limits = RunLimits()

    assert not limits.audio_too_fast(int(32000 * 8.5), run_elapsed_s=0.5)  # under 1.5 × 0.5 + 8 = 8.75 s
    assert limits.audio_too_fast(32000 * 9, run_elapsed_s=0.5)
    assert not limits.audio_too_fast(32000 * 150, run_elapsed_s=100.0)  # real-time speech never trips
    assert not RunLimits(max_audio_speed=None).audio_too_fast(10**9, 0)


async def test_audio_of_an_unfinished_turn_still_counts_toward_the_day(guard_parts, settings):
    redis, clock = guard_parts
    guards = guards_for(redis, clock, settings)
    transport, session = make(guards=guards)
    transport.put({"type": "start", "mission": "a1-cafe"})
    transport.put({"type": "turn_start"})
    for _ in range(5):
        transport.put(FRAME)
    transport.put(None)  # the socket drops mid-turn

    await run(session)

    assert await guards.audio_left_s(USER) == pytest.approx(60 * 60 - 0.5)


async def test_wall_time_per_run_is_capped():
    transport, session = make(limits=RunLimits(max_wall_s=0.2), idle_timeout_s=5)
    transport.put({"type": "start", "mission": "a1-cafe"})

    await run(session)

    assert refusal(transport) == ("run_limit", 4429)


async def test_stray_audio_frames_do_not_keep_an_idle_socket_open():
    transport, session = make(idle_timeout_s=0.3)
    transport.put({"type": "start", "mission": "a1-cafe"})

    async def drip():
        for _ in range(10):
            await asyncio.sleep(0.1)
            transport.put(FRAME)  # no turn is open

    dripping = asyncio.create_task(drip())
    started = asyncio.get_running_loop().time()
    await run(session)
    elapsed = asyncio.get_running_loop().time() - started
    dripping.cancel()

    assert refusal(transport) == ("idle_timeout", 4408)
    assert elapsed < 0.8  # closed while the frames were still dripping in


@pytest.fixture
def guard_parts():
    redis = FakeAsyncRedis(decode_responses=True)
    clock = MovableClock()
    return redis, clock


def guards_for(redis, clock, settings, **limits):
    tuned = settings.model_copy(update=limits)
    return RedisMissionGuards(redis, lambda: tuned, clock, hold_s=960)


async def test_connects_per_learner_per_hour(guard_parts, settings):
    guards = guards_for(*guard_parts, settings, ws_connects_per_user_per_hour=2)
    transport, session = make(guards=guards)
    allowed = [await guards.connect_allowed(USER) for _ in range(2)]

    await run(session)

    assert allowed == [True, True]
    assert refusal(transport) == ("rate_limited", 4429)


async def test_runs_per_learner_per_hour(guard_parts, settings):
    guards = guards_for(*guard_parts, settings, mission_runs_per_user_per_hour=1)
    assert await guards.run_allowed(USER)
    transport, session = make(guards=guards)
    transport.put({"type": "start", "mission": "a1-cafe"})

    await run(session)

    assert refusal(transport) == ("rate_limited", 4429)
    assert not transport.of_type("mission")


async def test_speech_streams_are_capped_across_sockets(guard_parts, settings):
    guards = guards_for(*guard_parts, settings, stt_max_streams=1)
    assert await guards.acquire_stt("someone-else")
    transport, session = make(guards=guards)
    transport.put({"type": "start", "mission": "a1-cafe"})
    silent_turn(transport)

    await run(session)

    assert refusal(transport) == ("server_busy", 1013)
    await guards.release_stt("someone-else")
    assert await guards.acquire_stt("next")


async def test_a_speech_slot_is_given_back_when_the_socket_ends(guard_parts, settings):
    guards = guards_for(*guard_parts, settings, stt_max_streams=1)
    transport, session = make(guards=guards)
    transport.put({"type": "start", "mission": "a1-cafe"})
    silent_turn(transport)
    transport.put(None)

    await run(session)

    assert await guards.acquire_stt("next")


async def test_the_daily_audio_budget_stops_new_turns(guard_parts, settings):
    redis, clock = guard_parts
    guards = guards_for(redis, clock, settings, daily_audio_minutes=1)
    await guards.add_audio(USER, 59.9)
    transport, session = make(guards=guards, limits=RunLimits(max_audio_speed=None))
    transport.put({"type": "start", "mission": "a1-cafe"})
    silent_turn(transport, frames=2)  # 0.2 s: the budget is now used up
    silent_turn(transport)

    await run(session)

    assert len(transport.of_type("heard")) == 1
    assert refusal(transport) == ("daily_audio_limit", 4429)
    clock.advance(days=1)
    assert await guards.audio_left_s(USER) == 60


async def test_socket_slots_hold_across_processes_and_expire(guard_parts):
    redis, clock = guard_parts
    first_process = RedisSessionSlots(redis, per_user=2, clock=clock, hold_s=960)
    second_process = RedisSessionSlots(redis, per_user=2, clock=clock, hold_s=960)

    assert await first_process.acquire(USER, "a") and await second_process.acquire(USER, "b")
    assert not await second_process.acquire(USER, "c")
    assert await first_process.acquire(USER, "a")  # the same socket asking again
    await first_process.release(USER, "a")
    assert await second_process.acquire(USER, "c")
    clock.advance(seconds=961)  # a process died holding "b" and "c"
    assert await first_process.acquire(USER, "d") and await first_process.acquire(USER, "e")


async def test_slot_expiry_follows_the_clock(guard_parts):
    redis, clock = guard_parts
    slots = RedisSessionSlots(redis, per_user=1, clock=clock, hold_s=10)
    await slots.acquire(USER, "a")
    clock.advance(**{"seconds": timedelta(seconds=11).total_seconds()})

    assert await slots.acquire(USER, "b")
