"""Detour edge cases found in review: grading order, ties, late retries, safety stops, deleted learners."""

import pytest
from sqlalchemy import func, select, update

from app.modules.assessment.models import Assessment
from app.modules.assessment.pipeline import mark_partial
from app.modules.identity.models import User
from app.modules.mission.runs import AccountClosed
from app.modules.review.models import Detour
from tests.assessment.helpers import signed_in
from tests.review.helpers import TASKS, ScriptedGrader, finished_run, fresh_headers, grade, graded_run

WEAK_FLUENCY = ScriptedGrader({"fluency": 0.5})


async def detour_of(client, headers):
    return (await client.get("/v1/path?level=A1", headers=headers)).json()["data"]["detour"]


async def detours_for(app, user_id):
    async with app.state.sessionmaker() as session:
        return (await session.scalars(select(Detour).where(Detour.user_id == user_id))).all()


async def test_runs_graded_out_of_order_still_make_a_streak(app, client):
    user_id, _ = await signed_in(client)
    first = await finished_run(app, user_id, TASKS[0])
    second = await finished_run(app, user_id, TASKS[1])

    await grade(app, second, WEAK_FLUENCY)  # the queue graded the later run first
    await grade(app, first, WEAK_FLUENCY)

    detour = await detour_of(client, fresh_headers(app, user_id))
    assert detour["reason"] == "fluency" and detour["task_id"] == TASKS[1]  # the latest run's task


async def test_runs_that_finish_at_the_same_moment_are_ordered_by_id(app, client):
    user_id, _ = await signed_in(client)
    await graded_run(app, user_id, TASKS[0])
    a = await finished_run(app, user_id, TASKS[1])
    b = await finished_run(app, user_id, TASKS[2], tick=False)  # same finish time as `a`

    await grade(app, a, WEAK_FLUENCY)
    await grade(app, b, WEAK_FLUENCY)

    detour = await detour_of(client, fresh_headers(app, user_id))
    newest_task = TASKS[1] if a > b else TASKS[2]  # ties break on run id, highest = newest
    assert detour["reason"] == "fluency" and detour["task_id"] == newest_task


async def test_a_late_retry_never_opens_a_detour_for_an_old_run(app, client):
    user_id, _ = await signed_in(client)
    await graded_run(app, user_id, TASKS[0], WEAK_FLUENCY)
    old = await finished_run(app, user_id, TASKS[1])
    app.state.clock.advance(days=2)

    await grade(app, old, WEAK_FLUENCY)

    assert await detour_of(client, fresh_headers(app, user_id)) is None


async def test_a_swearing_answer_is_graded_with_points_off_and_the_word_hidden(app, client):
    """Owner, 11 Dec 2026: the attempt is always graded; swear words cost points and are never shown."""
    user_id, _ = await signed_in(client)
    rude = [("what the fuck is this", {"en": 1.0}, False, True, 2000)]
    run_id = await finished_run(app, user_id, TASKS[0], turns=rude)

    report = await grade(app, run_id, ScriptedGrader())

    assert report.status == "done" and report.deduction == 0.5
    assert report.total == round(report.average - 0.5, 1)
    assert "fuck" not in report.model_dump_json() and report.turns[0].text == "what the f*** is this"
    assert [(s.severity, s.start, s.end) for s in report.swears] == [("obscene", 9, 13)]


async def test_a_partial_run_on_the_detour_task_completes_it(app, client):
    user_id, _ = await signed_in(client)
    await graded_run(app, user_id, TASKS[0], WEAK_FLUENCY)
    await graded_run(app, user_id, TASKS[1], WEAK_FLUENCY)
    retry = await finished_run(app, user_id, TASKS[1])

    async with app.state.sessionmaker() as session:
        await mark_partial(session, retry, now=app.state.clock())

    [detour] = await detours_for(app, user_id)
    assert detour.status == "done" and detour.closed_run_id == retry


async def test_skipping_rests_that_reason_for_three_days(app, client):
    user_id, headers = await signed_in(client)
    await graded_run(app, user_id, TASKS[0], WEAK_FLUENCY)
    await graded_run(app, user_id, TASKS[1], WEAK_FLUENCY)
    await client.post(f"/v1/detours/{(await detour_of(client, headers))['id']}/skip", headers=headers)

    await graded_run(app, user_id, TASKS[2], WEAK_FLUENCY)

    assert await detour_of(client, fresh_headers(app, user_id)) is None


async def test_nothing_is_written_for_a_deleted_learner(app, client):
    user_id, _ = await signed_in(client)
    await graded_run(app, user_id, TASKS[0], WEAK_FLUENCY)
    run_id = await finished_run(app, user_id, TASKS[1])
    async with app.state.sessionmaker() as session:
        await session.execute(update(User).where(User.id == user_id).values(deleted_at=app.state.clock()))
        await session.commit()

    with pytest.raises(AccountClosed):
        await grade(app, run_id, WEAK_FLUENCY)

    async with app.state.sessionmaker() as session:
        reports = select(func.count()).select_from(Assessment).where(Assessment.report.is_not(None))
        graded = await session.scalar(reports.where(Assessment.run_id == run_id))
    assert graded == 0 and await detours_for(app, user_id) == []
