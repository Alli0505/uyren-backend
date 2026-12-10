"""The mission socket checks the quota gate at start and claims the day's slot at the learner's first turn."""

import asyncio
from dataclasses import dataclass, field

from app.modules.mission.coach import ScriptedDana
from app.modules.mission.session import ActiveSessions, MissionDeps, MissionSession
from tests.mission.fakes import FakeCatalog, FakeRecorder, FakeStt, FakeTransport, FakeTts, en
from tests.mission.test_session import CAFE, USER, allow


@dataclass
class FakeQuota:
    answers: list[bool]
    asked: list = field(default_factory=list)

    async def allows(self, user_id, task_id) -> bool:
        self.asked.append(("allows", user_id, task_id))
        return self.answers.pop(0)

    async def claim(self, user_id, task_id, run_id) -> bool:
        self.asked.append(("claim", user_id, task_id, run_id))
        return self.answers.pop(0)


def make(quota, recorder=None):
    transport = FakeTransport()
    deps = MissionDeps(
        stt=FakeStt([en("Hello, nice to meet you"), en("I would like plov and tea")]),
        reply=ScriptedDana(chunk_delay_s=0),
        tts=FakeTts(),
        authorize=allow,
        limiter=ActiveSessions(per_user=2),
        catalog=FakeCatalog({"a1-cafe": CAFE}),
        recorder=recorder or FakeRecorder(),
        quota=quota,
        auth_timeout_s=0.2,
        idle_timeout_s=1.0,
        tts_timeout_s=0.2,
    )
    return transport, MissionSession(transport, deps)


def opening(transport):
    transport.put({"type": "auth", "access_token": "good"})
    transport.put({"type": "start", "mission": "a1-cafe"})


def speak(transport):
    transport.put({"type": "turn_start"})
    transport.put(b"\x00" * 3200)
    transport.put({"type": "turn_end"})


async def test_a_used_free_mission_refuses_the_start_without_recording_a_run():
    quota, recorder = FakeQuota([False]), FakeRecorder()
    transport, session = make(quota, recorder)
    opening(transport)

    await asyncio.wait_for(session.run(), 2)

    assert transport.of_type("error") == [
        {"type": "error", "code": "quota_exceeded", "message": "This set is not open to you yet"}
    ]
    assert transport.closed_with == 4402
    assert recorder.started == [] and transport.of_type("mission") == []
    assert quota.asked == [("allows", USER, "S-A1-PL-01")]


async def test_the_first_turn_claims_for_this_run_and_later_turns_do_not():
    quota, recorder = FakeQuota([True, True]), FakeRecorder()
    transport, session = make(quota, recorder)
    opening(transport)
    speak(transport)
    speak(transport)
    transport.put(None)

    await asyncio.wait_for(session.run(), 2)

    assert quota.asked == [("allows", USER, "S-A1-PL-01"), ("claim", USER, "S-A1-PL-01", recorder.run_id)]
    assert len(transport.of_type("heard")) == 2


async def test_a_refused_claim_at_the_first_turn_closes_before_anything_is_heard():
    quota, recorder = FakeQuota([True, False]), FakeRecorder()
    transport, session = make(quota, recorder)
    opening(transport)
    speak(transport)

    await asyncio.wait_for(session.run(), 2)

    assert transport.of_type("error")[0]["code"] == "quota_exceeded"
    assert transport.closed_with == 4402
    assert transport.of_type("heard") == [] and recorder.turns == []


async def test_without_a_quota_gate_missions_are_unlimited():
    transport = FakeTransport()
    deps = MissionDeps(
        stt=FakeStt([en("Hello, nice to meet you")]),
        reply=ScriptedDana(chunk_delay_s=0),
        tts=FakeTts(),
        authorize=allow,
        limiter=ActiveSessions(per_user=2),
        catalog=FakeCatalog({"a1-cafe": CAFE}),
        recorder=FakeRecorder(),
        auth_timeout_s=0.2,
        idle_timeout_s=1.0,
        tts_timeout_s=0.2,
    )
    opening(transport)
    speak(transport)
    transport.put(None)

    await asyncio.wait_for(MissionSession(transport, deps).run(), 2)

    assert len(transport.of_type("heard")) == 1


class Broken:
    def __init__(self, fail_claim: bool) -> None:
        self.fail_claim = fail_claim

    async def allows(self, user_id, task_id) -> bool:
        raise RuntimeError("database down")

    async def claim(self, user_id, task_id, run_id) -> bool:
        if self.fail_claim:
            raise RuntimeError("database down")
        return True


async def test_a_failing_check_at_start_lets_the_first_turn_decide():
    transport, session = make(Broken(fail_claim=False))
    opening(transport)
    speak(transport)
    transport.put(None)

    await asyncio.wait_for(session.run(), 2)

    assert transport.of_type("mission") and len(transport.of_type("heard")) == 1


async def test_a_failing_claim_ends_the_mission_rather_than_give_it_away():
    transport, session = make(Broken(fail_claim=True))
    opening(transport)
    speak(transport)

    await asyncio.wait_for(session.run(), 2)

    assert transport.of_type("error")[0]["code"] == "internal_error"
    assert transport.closed_with == 4500 and transport.of_type("heard") == []
