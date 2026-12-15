"""Sessions passed with 60 of 100 or more, per skill (docs/progress-v1.md, "Passed sessions")."""

from sqlalchemy import select

from app.modules.assessment.models import DONE, Assessment
from app.modules.comprehension.models import ComprehensionRun
from app.modules.curriculum.models import Mission, Unit
from app.modules.mission.runs import record_finish, record_start
from tests.curriculum.done_helpers import done, learner
from tests.curriculum.sets_helpers import seed_sets


async def _missions(app, level: str, kind: str) -> list[Mission]:
    async with app.state.sessionmaker() as session:
        rows = await session.scalars(
            select(Mission)
            .join(Unit, Unit.id == Mission.unit_id)
            .where(Unit.level == level, Mission.kind == kind)
            .order_by(Unit.position, Mission.position)
        )
        return list(rows.all())


async def _sessions(client, headers, level="A1"):
    return (await client.get(f"/v1/progress?level={level}", headers=headers)).json()["data"]["sessions"]


async def _answer(app, user_id, mission: Mission, correct: int, total: int = 5) -> None:
    async with app.state.sessionmaker() as session:
        session.add(
            ComprehensionRun(
                user_id=user_id,
                source=mission.kind,
                item_id=mission.library_id,
                answers={},
                correct=correct,
                total=total,
                item_hash="h",
                finished_at=app.state.clock(),
            )
        )
        await session.commit()


async def _speak(app, user_id, mission: Mission, total: float, max_total: float | None) -> None:
    async with app.state.sessionmaker() as session:
        now = app.state.clock()
        run_id = await record_start(session, user_id, mission.id, mission.tilmate_task_id, now=now)
        await record_finish(session, run_id, turns=1, covered=["p1"], total=3, now=now)
        report = {"total": total, "areas": []} | ({"max_total": max_total} if max_total else {})
        session.add(Assessment(run_id=run_id, status=DONE, report=report, queued_at=now, updated_at=now))
        await session.commit()


async def test_a_new_learner_has_the_totals_of_the_level(app, client):
    await seed_sets(app, {"A1": 2, "B1": 1})
    _, headers = await learner(client)
    data = await _sessions(client, headers)
    assert data["pass_score"] == 60
    for skill in ("speaking", "listening", "reading", "writing"):
        kind = "task" if skill == "speaking" else skill
        assert data[skill] == {"passed": 0, "total": len(await _missions(app, "A1", kind))}
        assert data[skill]["total"] > 0


async def test_listening_and_reading_count_the_best_result_once(app, client):
    await seed_sets(app, {"A1": 2, "B1": 1})
    user_id, headers = await learner(client)
    first, second, third, *_ = await _missions(app, "A1", "reading")
    await _answer(app, user_id, first, correct=5)
    await _answer(app, user_id, first, correct=4)  # the same text again
    await _answer(app, user_id, first, correct=1)  # a worse retake takes nothing away
    await _answer(app, user_id, second, correct=3)  # 60 exactly
    await _answer(app, user_id, third, correct=2)  # 40
    data = await _sessions(client, headers)
    assert data["reading"]["passed"] == 2 and data["listening"]["passed"] == 0


async def test_speaking_counts_by_the_reports_own_maximum(app, client):
    await seed_sets(app, {"A1": 2, "B1": 1})
    user_id, headers = await learner(client)
    a, b, c, *_ = await _missions(app, "A1", "task")
    await _speak(app, user_id, a, total=6.0, max_total=10.0)
    await _speak(app, user_id, b, total=5.9, max_total=10.0)
    await _speak(app, user_id, c, total=4.0, max_total=None)  # out of 6: 67
    assert (await _sessions(client, headers))["speaking"]["passed"] == 2


async def test_writing_counts_from_six_of_ten(app, client):
    await seed_sets(app, {"A1": 2, "B1": 1})
    user_id, headers = await learner(client)
    a, b, *_ = await _missions(app, "A1", "writing")
    await done(app, user_id, a, total=6.0)
    await done(app, user_id, b, total=5.5)
    assert (await _sessions(client, headers))["writing"]["passed"] == 1


async def test_another_learner_and_another_level_do_not_count(app, client):
    await seed_sets(app, {"A1": 2, "B1": 1})
    user_id, headers = await learner(client)
    first, *_ = await _missions(app, "A1", "reading")
    await _answer(app, user_id, first, correct=5)
    _, other = await learner(client, "someone-else-entirely-0001")
    assert (await _sessions(client, other))["reading"]["passed"] == 0
    assert (await _sessions(client, headers, "B1"))["reading"]["passed"] == 0
