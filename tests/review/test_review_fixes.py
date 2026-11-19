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


async def test_runs_graded_out_of_order_still_make_a_streak(app, client, sender):
    user_id, _ = await signed_in(client, sender)
    first = await finished_run(app, user_id, TASKS[0])
    second = await finished_run(app, user_id, TASKS[1])

    await grade(app, second, WEAK_FLUENCY)  # the queue graded the later run first
    await grade(app, first, WEAK_FLUENCY)

    detour = await detour_of(client, fresh_headers(app, user_id))
    assert detour["reason"] == "fluency" and detour["task_id"] == TASKS[1]  # the latest run's task


async def test_runs_that_finish_at_the_same_moment_are_ordered_by_id(app, client, sender):
    user_id, _ = await signed_in(client, sender)
    await graded_run(app, user_id, TASKS[0])
    a = await finished_run(app, user_id, TASKS[1])
    b = await finished_run(app, user_id, TASKS[2], tick=False)  # same finish time as `a`

    await grade(app, a, WEAK_FLUENCY)
    await grade(app, b, WEAK_FLUENCY)

    detour = await detour_of(client, fresh_headers(app, user_id))
    newest_task = TASKS[1] if a > b else TASKS[2]  # ties break on run id, highest = newest
    assert detour["reason"] == "fluency" and detour["task_id"] == newest_task


async def test_a_late_retry_never_opens_a_detour_for_an_old_run(app, client, sender):
    user_id, _ = await signed_in(client, sender)
    await graded_run(app, user_id, TASKS[0], WEAK_FLUENCY)
    old = await finished_run(app, user_id, TASKS[1])
    app.state.clock.advance(days=2)

    await grade(app, old, WEAK_FLUENCY)

    assert await detour_of(client, fresh_headers(app, user_id)) is None


async def test_a_blocked_report_never_opens_a_detour(app, client, sender):
    user_id, headers = await signed_in(client, sender)
    rude = [("what the fuck is this", {"en": 1.0}, False, True, 2000)]
    for task_id in TASKS[:2]:
        run_id = await finished_run(app, user_id, task_id, turns=rude)
        report = await grade(app, run_id, ScriptedGrader({"fluency": 0.1}, corrections=5))
        assert report.status == "blocked"

    assert await detour_of(client, headers) is None


async def test_a_partial_run_on_the_detour_task_completes_it(app, client, sender):
    user_id, _ = await signed_in(client, sender)
    await graded_run(app, user_id, TASKS[0], WEAK_FLUENCY)
    await graded_run(app, user_id, TASKS[1], WEAK_FLUENCY)
    retry = await finished_run(app, user_id, TASKS[1])

    async with app.state.sessionmaker() as session:
        await mark_partial(session, retry, now=app.state.clock())

    [detour] = await detours_for(app, user_id)
    assert detour.status == "done" and detour.closed_run_id == retry


async def test_skipping_rests_that_reason_for_three_days(app, client, sender):
    user_id, headers = await signed_in(client, sender)
    await graded_run(app, user_id, TASKS[0], WEAK_FLUENCY)
    await graded_run(app, user_id, TASKS[1], WEAK_FLUENCY)
    await client.post(f"/v1/detours/{(await detour_of(client, headers))['id']}/skip", headers=headers)

    await graded_run(app, user_id, TASKS[2], WEAK_FLUENCY)

    assert await detour_of(client, fresh_headers(app, user_id)) is None


async def test_nothing_is_written_for_a_deleted_learner(app, client, sender):
    user_id, _ = await signed_in(client, sender)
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
