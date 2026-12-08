"""Placement edge cases found in review: progress, lost level writes, stale overwrites, deleted learners."""

import asyncio

import pytest
from sqlalchemy import update

from app.modules.identity.models import User
from app.modules.mission.runs import AccountClosed, finished_task_ids, record_finish
from app.modules.placement.models import CHOSEN, PATH_COMPLETED, LearnerLevel
from app.modules.placement.service import finish_placement, set_level
from app.modules.speech.ports import Transcript
from app.worker import _rescore_placements
from tests.assessment.helpers import signed_in
from tests.placement.test_level_and_finish import placement_run
from tests.placement.test_session import make, start


async def test_a_placement_is_not_a_mission_in_progress(app, client):
    user_id, headers = await signed_in(client)
    await placement_run(app, user_id)

    data = (await client.get("/v1/progress?level=A1", headers=headers)).json()["data"]

    assert data["streak"] == {"days": 0, "today_done": False, "best": 0}
    assert data["totals"] == {"missions": 0, "minutes_spoken": 0}
    assert all(day["missions"] == 0 for day in data["week"])


async def test_a_placement_has_no_report_and_is_not_a_path_mission(app, client):
    user_id, headers = await signed_in(client)
    run_id = await placement_run(app, user_id)

    report = await client.get(f"/v1/runs/{run_id}/report", headers=headers)

    assert report.status_code == 404
    async with app.state.sessionmaker() as session:
        assert await finished_task_ids(session, user_id) == set()


async def test_an_older_placement_never_overwrites_a_newer_level(app, client):
    user_id, headers = await signed_in(client)
    run_id = await placement_run(app, user_id)
    app.state.clock.advance(minutes=5)
    async with app.state.sessionmaker() as session:  # the learner finished the path's level meanwhile
        await set_level(session, user_id, "C1", PATH_COMPLETED, app.state.clock())

    async with app.state.sessionmaker() as session:
        await finish_placement(session, run_id, now=app.state.clock())  # a late retry of the same call

    async with app.state.sessionmaker() as session:
        row = await session.get(LearnerLevel, user_id)
    assert row.level == "C1" and row.source == PATH_COMPLETED


async def test_the_sweeper_sets_a_level_that_was_lost_at_finish(app, client):
    user_id, _ = await signed_in(client)
    run_id = await placement_run(app, user_id, finish=False)
    async with app.state.sessionmaker() as session:
        await record_finish(session, run_id, 5, [], 5, now=app.state.clock())  # the level write failed
    app.state.clock.advance(minutes=10)

    async with app.state.sessionmaker() as session:
        fixed = await _rescore_placements(session, app.state.clock())

    assert fixed == 1
    async with app.state.sessionmaker() as session:
        row = await session.get(LearnerLevel, user_id)
    assert row.level == "B1" and row.placement_run_id == run_id
    async with app.state.sessionmaker() as session:
        assert await _rescore_placements(session, app.state.clock()) == 0  # once only


async def test_no_level_is_written_for_a_deleted_learner(app, client):
    user_id, _ = await signed_in(client)
    async with app.state.sessionmaker() as session:
        await session.execute(update(User).where(User.id == user_id).values(deleted_at=app.state.clock()))
        await session.commit()

    async with app.state.sessionmaker() as session:
        with pytest.raises(AccountClosed):
            await set_level(session, user_id, "B1", CHOSEN, app.state.clock())
    async with app.state.sessionmaker() as session:
        assert await session.get(LearnerLevel, user_id) is None


async def test_dana_does_not_ask_for_english_again_during_placement():
    transport, _, session = make([Transcript("мен білмеймін", {"kk": 1.0})])
    start(transport, 1)

    await asyncio.wait_for(session.run(), 3)

    reply = " ".join(m["text"] for m in transport.of_type("dana") if m.get("final") and m["turn"] == 1)
    assert "Ағылшынша" not in reply and "weekend" in reply
