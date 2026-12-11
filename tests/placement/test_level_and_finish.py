"""The learner's level on the server, set by hand or by a finished placement call (docs/placement-v1.md)."""

from sqlalchemy import func, select, update

from app.modules.account.purge import purge_user
from app.modules.assessment.models import Assessment
from app.modules.curriculum.gate import DbQuotaGate
from app.modules.identity.models import User
from app.modules.mission.catalog import load_script
from app.modules.mission.runs import MissionRun, TurnRecord, record_finish, record_start, record_turn
from app.modules.placement.models import LearnerLevel
from app.modules.placement.script import PLACEMENT_REF, PLACEMENT_TASK_ID
from app.worker import _adopt_orphans
from tests.assessment.helpers import signed_in
from tests.billing.helpers import TASKS, grant_plus, run_at, seed_tasks
from tests.curriculum.done_helpers import done_all
from tests.curriculum.sets_helpers import seed_sets, set_missions

B1_ANSWERS = [
    "My name is Aliya and I am from Almaty",
    "At the weekend I usually meet my friends and walk",
    "Last summer I went to Turkestan with my family and we saw the old city",
    "I think so",
    "",
]


async def placement_run(app, user_id, answers=B1_ANSWERS, finish=True, counted=True):
    now = app.state.clock()
    async with app.state.sessionmaker() as session:
        run_id = await record_start(session, user_id, None, PLACEMENT_TASK_ID, now=now)
        if counted:
            await session.execute(update(MissionRun).where(MissionRun.id == run_id).values(counted_at=now))
            await session.commit()
        for i, text in enumerate(answers, start=1):
            record = TurnRecord(i, f"p{i}", text, {"en": 1.0} if text else {}, False, bool(text), 4000)
            await record_turn(session, run_id, record, None, now=now)
        if finish:
            await record_finish(session, run_id, len(answers), [], 5, now=now)
    if finish:
        await app.state.after_mission_finish(run_id)
    return run_id


async def level_of(client, headers):
    return (await client.get("/v1/level", headers=headers)).json()["data"]


async def test_a_new_learner_has_no_level_and_may_take_the_placement(client):
    _, headers = await signed_in(client)

    data = await level_of(client, headers)

    assert data == {
        "level": None,
        "source": None,
        "updated_at": None,
        "placement_available": True,
        "can_choose": True,
    }


async def test_a_learner_can_choose_a_level(client):
    _, headers = await signed_in(client)

    put = await client.put("/v1/level", json={"level": "B2"}, headers=headers)

    assert put.status_code == 200 and put.json()["data"]["level"] == "B2"
    data = await level_of(client, headers)
    assert data["level"] == "B2" and data["source"] == "chosen" and data["updated_at"]


async def test_only_known_levels_can_be_chosen(client):
    _, headers = await signed_in(client)

    assert (await client.put("/v1/level", json={"level": "D1"}, headers=headers)).status_code == 422


async def test_level_needs_a_signed_in_learner(client):
    assert (await client.get("/v1/level")).status_code == 401


async def test_the_catalog_serves_the_placement_call(app):
    async with app.state.sessionmaker() as session:
        script = await load_script(session, PLACEMENT_REF)

    assert script is not None and script.task_id == PLACEMENT_TASK_ID and len(script.points) == 5


async def test_a_finished_placement_sets_the_level_and_is_never_graded(app, client):
    user_id, headers = await signed_in(client)
    await client.put("/v1/level", json={"level": "A1"}, headers=headers)

    run_id = await placement_run(app, user_id)

    data = await level_of(client, headers)
    assert data["level"] == "B1" and data["source"] == "placement"
    result = (await client.get(f"/v1/runs/{run_id}/placement", headers=headers)).json()["data"]
    assert result["level"] == "B1" and result["provisional"] is True
    assert [s["passed"] for s in result["steps"]] == [True, True, True, False, False]
    assert app.state.grading_queue.enqueued == []
    async with app.state.sessionmaker() as session:
        graded = await session.scalar(select(func.count()).select_from(Assessment))
    assert graded == 0


async def test_the_sweeper_never_adopts_a_placement_run(app, client):
    user_id, _ = await signed_in(client)
    await placement_run(app, user_id)
    app.state.clock.advance(hours=1)

    async with app.state.sessionmaker() as session:
        adopted = await _adopt_orphans(session, app.state.clock())

    assert adopted == 0


async def test_placement_results_are_private_and_only_for_finished_placements(app, client):
    await seed_tasks(app)
    user_id, headers = await signed_in(client)
    finished = await placement_run(app, user_id)
    unfinished = await placement_run(app, user_id, finish=False)
    mission = await run_at(app, user_id, app.state.clock(), finished=True)
    _, stranger = await signed_in(client, account="learner-7019998877")

    assert (await client.get(f"/v1/runs/{finished}/placement", headers=stranger)).status_code == 404
    assert (await client.get(f"/v1/runs/{unfinished}/placement", headers=headers)).status_code == 404
    assert (await client.get(f"/v1/runs/{mission}/placement", headers=headers)).status_code == 404


async def test_placement_runs_stay_out_of_the_history(app, client):
    user_id, headers = await signed_in(client)
    await placement_run(app, user_id)

    items = (await client.get("/v1/runs", headers=headers)).json()["data"]["items"]

    assert items == []


async def test_placement_has_its_own_daily_limit(app, client):
    await seed_tasks(app)
    user_id, headers = await signed_in(client)
    await grant_plus(app, user_id, app.state.clock())
    gate = DbQuotaGate(app.state.sessionmaker, app.state.clock)
    await run_at(app, user_id, app.state.clock(), finished=True)  # a mission done today takes nothing from it

    assert await gate.allows(user_id, PLACEMENT_TASK_ID) is True
    await placement_run(app, user_id)

    assert await gate.allows(user_id, PLACEMENT_TASK_ID) is False
    assert (await level_of(client, headers))["placement_available"] is False
    assert await gate.allows(user_id, TASKS[1]) is True  # free practice with Plus is not held back
    app.state.clock.advance(days=1)
    assert await gate.allows(user_id, PLACEMENT_TASK_ID) is True


async def test_a_placement_does_not_close_the_first_set(app, client):
    await seed_sets(app, {"B1": 1})
    user_id, _ = await signed_in(client)
    gate = DbQuotaGate(app.state.sessionmaker, app.state.clock)

    await placement_run(app, user_id)  # places the learner at B1

    first = (await set_missions(app, "B1"))[0]
    await done_all(app, user_id, first[:3])  # the speaking step is next
    assert await gate.allows(user_id, first[3].tilmate_task_id) is True


async def test_a_cut_off_placement_can_be_tried_three_times(app, client):
    user_id, _ = await signed_in(client)
    gate = DbQuotaGate(app.state.sessionmaker, app.state.clock)

    for _ in range(3):
        assert await gate.allows(user_id, PLACEMENT_TASK_ID) is True
        run_id = await placement_run(app, user_id, finish=False, counted=False)
        assert await gate.claim(user_id, PLACEMENT_TASK_ID, run_id) is True

    assert await gate.allows(user_id, PLACEMENT_TASK_ID) is False


async def test_account_deletion_erases_the_level(app, client):
    user_id, headers = await signed_in(client)
    await client.put("/v1/level", json={"level": "B1"}, headers=headers)

    async with app.state.sessionmaker() as session:
        await session.execute(update(User).where(User.id == user_id).values(deleted_at=app.state.clock()))
        await session.commit()
        await purge_user(session, user_id, app.state.audio_store, now=app.state.clock())
        left = await session.scalar(
            select(func.count()).select_from(LearnerLevel).where(LearnerLevel.user_id == user_id)
        )

    assert left == 0


async def test_a_placement_finished_for_a_deleted_learner_sets_nothing(app, client):
    user_id, _ = await signed_in(client)
    run_id = await placement_run(app, user_id, finish=False)
    async with app.state.sessionmaker() as session:
        await record_finish(session, run_id, 5, [], 5, now=app.state.clock())
        await session.execute(update(User).where(User.id == user_id).values(deleted_at=app.state.clock()))
        await session.commit()

    await app.state.after_mission_finish(run_id)

    async with app.state.sessionmaker() as session:
        assert await session.get(LearnerLevel, user_id) is None
