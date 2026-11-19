"""On the mission socket, the placement call moves on after every answer and has its own daily limit."""

import asyncio

from app.modules.mission.coach import ScriptedDana
from app.modules.mission.session import ActiveSessions, MissionDeps, MissionSession
from app.modules.placement.script import PLACEMENT_REF, PLACEMENT_TASK_ID, placement_script
from app.modules.speech.ports import Transcript
from tests.billing.test_session_quota import FakeQuota
from tests.mission.fakes import FakeCatalog, FakeRecorder, FakeStt, FakeTransport, FakeTts, en
from tests.mission.test_session import allow


def make(heard, quota=None):
    transport, recorder = FakeTransport(), FakeRecorder()
    deps = MissionDeps(
        stt=FakeStt(heard),
        reply=ScriptedDana(chunk_delay_s=0),
        tts=FakeTts(),
        authorize=allow,
        limiter=ActiveSessions(per_user=2),
        catalog=FakeCatalog({PLACEMENT_REF: placement_script()}),
        recorder=recorder,
        quota=quota,
        auth_timeout_s=0.2,
        idle_timeout_s=1.0,
        tts_timeout_s=0.2,
    )
    return transport, recorder, MissionSession(transport, deps)


def start(transport, turns):
    transport.put({"type": "auth", "access_token": "good"})
    transport.put({"type": "start", "mission": PLACEMENT_REF})
    for _ in range(turns):
        transport.put({"type": "turn_start"})
        transport.put(b"\x00" * 3200)
        transport.put({"type": "turn_end"})
    transport.put(None)


async def test_every_answer_moves_on_and_five_answers_end_the_call():
    heard = [
        en("I am Aliya from Almaty"),
        en("I don't know"),
        Transcript("мен білмеймін", {"kk": 1.0}),
        en("no"),
        en("I think it would be good"),
    ]
    transport, recorder, session = make(heard)
    start(transport, 5)

    await asyncio.wait_for(session.run(), 3)

    assert [m["next_point"] for m in transport.of_type("heard")] == ["p2", "p3", "p4", "p5", None]
    assert len(transport.of_type("mission_end")) == 1
    assert recorder.started[0][1] == PLACEMENT_TASK_ID
    assert [r.point_id for r, _ in recorder.turns] == ["p1", "p2", "p3", "p4", "p5"]


async def test_a_silent_turn_asks_the_same_question_again():
    transport, _, session = make([en(""), en("My name is Aliya")])
    start(transport, 2)

    await asyncio.wait_for(session.run(), 3)

    assert [m["next_point"] for m in transport.of_type("heard")] == ["p1", "p2"]


async def test_a_used_placement_closes_with_its_own_code():
    transport, recorder, session = make([], quota=FakeQuota([False]))
    start(transport, 0)

    await asyncio.wait_for(session.run(), 3)

    assert transport.closed_with == 4409
    assert transport.of_type("error")[0]["code"] == "placement_used"
    assert recorder.started == []
