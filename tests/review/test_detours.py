"""Detours: one optional extra mission when the reports show the same weak spot (docs/detours-v1.md)."""

import pytest
from sqlalchemy import func, select, update

from app.modules.account.purge import purge_user
from app.modules.assessment.models import Assessment
from app.modules.assessment.pipeline import assess_run, mark_partial
from app.modules.assessment.report import Area, is_weak
from app.modules.identity.models import User
from app.modules.mission.runs import record_finish, record_start
from app.modules.review.models import Detour
from tests.assessment.helpers import signed_in
from tests.curriculum.test_path import curriculum, missions_by_task  # noqa: F401 (fixture)
from tests.review.helpers import TASKS, ScriptedGrader, fresh_headers, graded_run

WEAK_FLUENCY = ScriptedGrader({"fluency": 0.5})


async def detour_of(client, headers, level="A1"):
    return (await client.get(f"/v1/path?level={level}", headers=headers)).json()["data"]["detour"]


async def test_two_weak_reports_in_a_row_open_a_detour_on_the_latest_task(app, client):
    user_id, headers = await signed_in(client)
    await graded_run(app, user_id, TASKS[0], WEAK_FLUENCY)
    after_one = await detour_of(client, headers)
    await graded_run(app, user_id, TASKS[1], WEAK_FLUENCY)

    detour = await detour_of(client, headers)

    assert after_one is None
    assert detour["reason"] == "fluency" and detour["task_id"] == TASKS[1]
    assert detour["title_en"] == f"Title of {TASKS[1]}" and detour["type_name_kk"]
    assert detour["mission_id"] is None  # no curriculum is published in this test
    assert detour["opened_at"].startswith("2026-06-01")


async def test_a_strong_report_between_two_weak_ones_breaks_the_streak(app, client):
    user_id, headers = await signed_in(client)
    await graded_run(app, user_id, TASKS[0], WEAK_FLUENCY)
    await graded_run(app, user_id, TASKS[1])
    await graded_run(app, user_id, TASKS[2], WEAK_FLUENCY)

    assert await detour_of(client, headers) is None


async def test_many_corrections_open_a_mistakes_detour_at_once(app, client):
    user_id, headers = await signed_in(client)
    await graded_run(app, user_id, TASKS[0], ScriptedGrader({"task": 0.2}))

    await graded_run(app, user_id, TASKS[1], ScriptedGrader({"task": 0.2}, corrections=3))

    detour = await detour_of(client, headers)
    assert detour["reason"] == "mistakes" and detour["task_id"] == TASKS[1]


async def test_two_corrections_are_not_enough(app, client):
    user_id, headers = await signed_in(client)

    await graded_run(app, user_id, TASKS[0], ScriptedGrader(corrections=2))

    assert await detour_of(client, headers) is None


async def test_task_comes_before_language_before_fluency(app, client):
    user_id, headers = await signed_in(client)
    weak = ScriptedGrader({"fluency": 0.1, "language": 0.1, "task": 0.6})
    await graded_run(app, user_id, TASKS[0], weak)
    await graded_run(app, user_id, TASKS[1], weak)

    assert (await detour_of(client, headers))["reason"] == "task"


async def test_an_unscored_area_never_opens_a_detour(app, client):
    user_id, headers = await signed_in(client)
    await graded_run(app, user_id, TASKS[0])
    await graded_run(app, user_id, TASKS[1])

    assert await detour_of(client, headers) is None  # pronunciation is not_scored (None) in both


async def test_finishing_the_detour_task_closes_it_and_the_same_reason_rests_three_days(app, client):
    user_id, headers = await signed_in(client)
    await graded_run(app, user_id, TASKS[0], WEAK_FLUENCY)
    await graded_run(app, user_id, TASKS[1], WEAK_FLUENCY)
    app.state.clock.advance(hours=2)

    await graded_run(app, user_id, TASKS[1], WEAK_FLUENCY)  # the detour, still weak

    headers = fresh_headers(app, user_id)
    assert await detour_of(client, headers) is None
    app.state.clock.advance(days=3, minutes=1)
    await graded_run(app, user_id, TASKS[2], WEAK_FLUENCY)
    headers = fresh_headers(app, user_id)
    reopened = await detour_of(client, headers)
    assert reopened["reason"] == "fluency" and reopened["task_id"] == TASKS[2]


async def test_another_task_does_not_close_the_detour(app, client):
    user_id, headers = await signed_in(client)
    await graded_run(app, user_id, TASKS[0], WEAK_FLUENCY)
    await graded_run(app, user_id, TASKS[1], WEAK_FLUENCY)

    await graded_run(app, user_id, TASKS[2])

    assert (await detour_of(client, headers))["task_id"] == TASKS[1]


async def test_only_one_detour_is_open_at_a_time(app, client):
    user_id, headers = await signed_in(client)
    await graded_run(app, user_id, TASKS[0], WEAK_FLUENCY)
    await graded_run(app, user_id, TASKS[0], WEAK_FLUENCY)

    await graded_run(app, user_id, TASKS[2], ScriptedGrader(corrections=5))

    async with app.state.sessionmaker() as session:
        open_count = await session.scalar(
            select(func.count()).select_from(Detour).where(Detour.status == "open")
        )
    assert open_count == 1 and (await detour_of(client, headers))["reason"] == "fluency"


async def test_grading_the_same_run_again_opens_no_second_detour(app, client):
    user_id, headers = await signed_in(client)
    await graded_run(app, user_id, TASKS[0], WEAK_FLUENCY)
    run_id = await graded_run(app, user_id, TASKS[1], WEAK_FLUENCY)
    detour = await detour_of(client, headers)
    await client.post(f"/v1/detours/{detour['id']}/skip", headers=headers)
    app.state.clock.advance(days=4)

    async with app.state.sessionmaker() as session:
        await assess_run(session, run_id, WEAK_FLUENCY, None, app.state.audio_store, now=app.state.clock())

    headers = fresh_headers(app, user_id)
    assert await detour_of(client, headers) is None


async def test_a_partial_report_neither_opens_nor_breaks_a_streak(app, client):
    user_id, headers = await signed_in(client)
    await graded_run(app, user_id, TASKS[0], WEAK_FLUENCY)
    async with app.state.sessionmaker() as session:
        run_id = await record_start(session, user_id, None, TASKS[2], now=app.state.clock())
        await record_finish(session, run_id, 0, [], 3, now=app.state.clock())
        await mark_partial(session, run_id, now=app.state.clock())
    assert await detour_of(client, headers) is None

    await graded_run(app, user_id, TASKS[1], WEAK_FLUENCY)

    assert (await detour_of(client, headers))["reason"] == "fluency"


async def test_skipping_hides_the_detour_and_only_works_once(app, client):
    user_id, headers = await signed_in(client)
    await graded_run(app, user_id, TASKS[0], WEAK_FLUENCY)
    await graded_run(app, user_id, TASKS[1], WEAK_FLUENCY)
    detour_id = (await detour_of(client, headers))["id"]
    _, stranger = await signed_in(client, account="learner-7019998877")

    theirs = await client.post(f"/v1/detours/{detour_id}/skip", headers=stranger)
    skipped = await client.post(f"/v1/detours/{detour_id}/skip", headers=headers)
    twice = await client.post(f"/v1/detours/{detour_id}/skip", headers=headers)

    assert theirs.status_code == 404
    assert skipped.status_code == 200 and skipped.json()["data"] == {"status": "skipped"}
    assert twice.status_code == 409 and twice.json()["error"]["code"] == "not_open"
    assert await detour_of(client, headers) is None


async def test_the_detour_carries_its_curriculum_mission_and_shows_on_every_level(
    app,
    client,
    curriculum,  # noqa: F811
):
    user_id, headers = await signed_in(client)
    missions = await missions_by_task(app)
    await graded_run(app, user_id, TASKS[0], WEAK_FLUENCY, mission_id=missions[TASKS[0]].id)
    await graded_run(app, user_id, TASKS[1], WEAK_FLUENCY, mission_id=missions[TASKS[1]].id)

    on_a1 = await detour_of(client, headers, "A1")
    on_a2 = await detour_of(client, headers, "A2")

    assert on_a1["mission_id"] == str(missions[TASKS[1]].id)
    assert on_a2 == on_a1


async def test_account_deletion_erases_detours(app, client):
    user_id, _ = await signed_in(client)
    await graded_run(app, user_id, TASKS[0], WEAK_FLUENCY)
    await graded_run(app, user_id, TASKS[1], WEAK_FLUENCY)

    async with app.state.sessionmaker() as session:
        await session.execute(update(User).where(User.id == user_id).values(deleted_at=app.state.clock()))
        await session.commit()
        await purge_user(session, user_id, app.state.audio_store, now=app.state.clock())
        left = await session.scalar(select(func.count()).select_from(Detour).where(Detour.user_id == user_id))

    assert left == 0


def test_weak_is_judged_against_each_areas_own_maximum():
    """Below 60 % of the area's own maximum (the tool's «Keep going»), on every scale."""
    assert [is_weak(Area(id="task", score=s, max=1.5)) for s in (0.8, 0.9)] == [True, False]
    assert [is_weak(Area(id="task", score=s, max=2.5)) for s in (1.4, 1.5)] == [True, False]
    assert [is_weak(Area(id="grammar", score=s, max=10.0)) for s in (5.9, 6.0)] == [True, False]
    assert not is_weak(Area(id="pronunciation", score=None, not_scored=True))


@pytest.mark.parametrize(("old_fluency", "opens"), [(0.6, True), (1.0, False)])
async def test_an_old_report_and_a_new_one_are_compared_fairly(app, client, old_fluency, opens):
    """A fluency of 1.0 was fine out of 1.5 and is weak out of 2.5: the same number, read by its own scale."""
    user_id, headers = await signed_in(client)
    old = await graded_run(app, user_id, TASKS[0])
    async with app.state.sessionmaker() as session:  # as graded before the scale changed
        row = await session.scalar(select(Assessment).where(Assessment.run_id == old))
        areas = [
            {**a, "max": 1.5, "score": old_fluency if a["id"] == "fluency" else a["score"] and 1.5}
            for a in row.report["areas"]
        ]
        row.report = {**row.report, "areas": areas, "total": 5.0, "max_total": 6.0}
        await session.commit()
    await graded_run(app, user_id, TASKS[1], ScriptedGrader({"fluency": 1.0}))

    detour = await detour_of(client, headers)

    assert (detour is not None) is opens
    assert detour is None or detour["reason"] == "fluency"
