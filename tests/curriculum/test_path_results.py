"""A done mission on the path points at the learner's latest finished result, so the app can open it."""

import uuid
from datetime import timedelta

from sqlalchemy import event

from app.modules.assessment.pipeline import assess_run, queue_assessment
from app.modules.comprehension.models import ComprehensionRun
from app.modules.mission.runs import TurnRecord, record_finish, record_start, record_turn
from app.modules.writing.models import GRADED, OFF_TOPIC, WritingAttempt
from tests.assessment.helpers import GOOD
from tests.curriculum.test_path import curriculum, missions_by_task, user  # noqa: F401 (fixture)
from tests.curriculum.test_path_comprehension import _speak, mixed_path  # noqa: F401 (fixture)
from tests.curriculum.test_path_writing import KINDS, _through_reading, writing_path  # noqa: F401 (fixture)
from tests.review.helpers import ScriptedGrader


async def _spoken(app, user_id, task_id, grade=True):
    """A finished run on the task, a minute after the last one; graded unless told not to."""
    app.state.clock.advance(minutes=1)
    now = app.state.clock()
    async with app.state.sessionmaker() as session:
        run_id = await record_start(session, user_id, None, task_id, now=now)
        for i, (text, languages, rescue, covered, ms) in enumerate(GOOD, start=1):
            await record_turn(
                session, run_id, TurnRecord(i, f"p{i}", text, languages, rescue, covered, ms), None, now
            )
        await record_finish(session, run_id, len(GOOD), ["p1"], 3, now=now)
        await queue_assessment(session, run_id, now=now)
        if grade:
            await assess_run(session, run_id, ScriptedGrader(), None, app.state.audio_store, now=now)
    return run_id


async def _missions(client, headers, extra=None):
    path = (await client.get("/v1/path?level=A1", headers={**headers, **(extra or {})})).json()["data"]
    return [m for unit in path["units"] for m in unit["missions"]], path


async def test_a_done_speaking_mission_names_its_latest_graded_run(app, client, curriculum):  # noqa: F811
    user_id, headers = await user(client)
    await _spoken(app, user_id, "S-A1-FA-01")
    second = await _spoken(app, user_id, "S-A1-FA-01")
    await _spoken(app, user_id, "S-A1-FA-01", grade=False)  # a retry still being graded
    await _spoken(app, user_id, "S-A1-FA-02", grade=False)

    missions, path = await _missions(client, headers)

    assert [m["state"] for m in missions[:3]] == ["done", "done", "now"]
    assert missions[0]["last_run_id"] == str(second)
    assert missions[1]["last_run_id"] is None  # done, nothing graded yet
    assert missions[2]["last_run_id"] is None and path["next"]["last_run_id"] is None
    report = (await client.get(f"/v1/runs/{missions[0]['last_run_id']}/report", headers=headers)).json()
    assert report["data"]["status"] == "done"


async def test_another_learners_results_never_show(app, client, curriculum):  # noqa: F811
    other, _ = await user(client)
    await _spoken(app, other, "S-A1-FA-01")
    data = await _tokens(client, "learner-7015550177")

    missions, _ = await _missions(client, data)

    assert missions[0]["state"] == "now" and missions[0]["last_run_id"] is None


async def _tokens(client, account):
    from tests.sign_in import tokens_for

    data = await tokens_for(client, account)
    return {"Authorization": f"Bearer {data['access_token']}"}


async def _answered(app, user_id, source, item_id, answers, correct, item_hash=None):
    app.state.clock.advance(minutes=1)
    run = ComprehensionRun(
        user_id=user_id,
        source=source,
        item_id=item_id,
        answers=answers,
        correct=correct,
        total=3,
        item_hash=item_hash or f"h-{item_id}",  # the seeded item's hash
        finished_at=app.state.clock(),
    )
    async with app.state.sessionmaker() as session:
        session.add(run)
        await session.commit()
        return run.id


async def test_a_done_listening_mission_carries_its_latest_result(app, client, mixed_path):  # noqa: F811
    user_id, headers = await user(client)
    await _speak(app, user_id, "S-A1-FA-01")
    await _speak(app, user_id, "S-A1-FA-02")
    await _answered(app, user_id, "listening", "L-A1-01", {"1": "at home", "2": "apples", "3": "Mum"}, 1)
    answers = {"1": "on the bus", "2": "apples", "3": "Mum"}
    latest = await _answered(app, user_id, "listening", "L-A1-01", answers, 2)

    missions, _ = await _missions(client, headers)

    listening = missions[2]
    assert listening["kind"] == "listening" and listening["state"] == "done"
    assert listening["last_result"] == {
        "run_id": str(latest),
        "correct": 2,
        "total": 3,
        "answers": answers,
        "finished_at": app.state.clock().isoformat(),
        "item_changed": False,
    }
    reading = next(m for m in missions if m["kind"] == "reading")
    assert reading["state"] != "done" and reading["last_result"] is None


async def test_a_result_without_stored_answers_or_on_a_changed_item_says_so(app, client, mixed_path):  # noqa: F811
    user_id, headers = await user(client)
    await _speak(app, user_id, "S-A1-FA-01")
    await _speak(app, user_id, "S-A1-FA-02")
    await _answered(app, user_id, "listening", "L-A1-01", {}, 1, item_hash="an-older-version")

    missions, _ = await _missions(client, headers)

    assert (
        missions[2]["last_result"]["answers"] is None and missions[2]["last_result"]["item_changed"] is True
    )


async def test_posting_results_keeps_the_answers_for_the_path(app, client, mixed_path):  # noqa: F811
    user_id, headers = await user(client)
    await _speak(app, user_id, "S-A1-FA-01")
    await _speak(app, user_id, "S-A1-FA-02")
    body = {
        "answers": [
            {"q_no": 1, "answer": "on the bus"},
            {"q_no": 2, "answer": "pears"},
            {"q_no": 3, "answer": "Dad"},
        ]
    }

    posted = await client.post("/v1/comprehension/listening/L-A1-01/results", json=body, headers=headers)
    again = await client.post("/v1/comprehension/listening/L-A1-01/results", json=body, headers=headers)
    missions, _ = await _missions(client, headers)

    assert posted.status_code == 200 and again.status_code == 200  # a retry is a new run, as before
    result = missions[2]["last_result"]
    assert (result["correct"], result["total"]) == (1, 3) and result["item_changed"] is False
    assert result["answers"] == {"1": "on the bus", "2": "pears", "3": "Dad"}


async def _written(app, user_id, task_id, status=GRADED, total=4.2):
    app.state.clock.advance(minutes=1)
    now = app.state.clock()
    attempt = WritingAttempt(
        id=uuid.uuid4(),
        user_id=user_id,
        task_id=task_id,
        text="t",
        lang="ru",
        pasted_chars=0,
        status=status,
        word_count=30,
        total=total if status == GRADED else None,
        created_at=now,
        updated_at=now,
        graded_at=now + timedelta(seconds=20) if status == GRADED else None,
    )
    async with app.state.sessionmaker() as session:
        session.add(attempt)
        await session.commit()
    return attempt.id


async def test_a_done_writing_mission_names_its_latest_graded_attempt(app, client, writing_path):  # noqa: F811
    user_id, headers = await user(client)
    await _through_reading(app, user_id)
    missions, _ = await _missions(client, headers, KINDS)
    writing = next(m for m in missions if m["kind"] == "writing")
    assert writing["last_attempt_id"] is None and writing["max_total"] == 6.0
    await _written(app, user_id, writing["writing_task_id"], total=4.4)
    latest = await _written(app, user_id, writing["writing_task_id"], total=3.9)
    await _written(app, user_id, writing["writing_task_id"], status=OFF_TOPIC)

    missions, _ = await _missions(client, headers, KINDS)

    writing = next(m for m in missions if m["kind"] == "writing")
    assert writing["state"] == "done" and writing["best_total"] == 4.4
    assert writing["last_attempt_id"] == str(latest)
    attempt = (await client.get(f"/v1/writing/attempts/{latest}", headers=headers)).json()["data"]
    assert attempt["status"] == "graded"


async def test_the_path_costs_the_same_queries_however_many_missions_are_done(app, client, mixed_path):  # noqa: F811
    user_id, headers = await user(client)
    statements: list[str] = []
    engine = app.state.engine.sync_engine

    def count(conn, cursor, statement, *_):
        statements.append(statement)

    async def queries() -> int:
        statements.clear()
        event.listen(engine, "before_cursor_execute", count)
        try:
            assert (await client.get("/v1/path?level=A1", headers=headers)).status_code == 200
        finally:
            event.remove(engine, "before_cursor_execute", count)
        return len(statements)

    await _spoken(app, user_id, "S-A1-FA-01")
    one_done = await queries()
    await _spoken(app, user_id, "S-A1-FA-02")
    await _answered(app, user_id, "listening", "L-A1-01", {"1": "x"}, 0)
    await _spoken(app, user_id, "S-A1-FA-03")
    await _spoken(app, user_id, "S-A1-FA-04")

    assert await queries() == one_done
