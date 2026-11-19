import uuid

import pytest
from sqlalchemy import select

from app.modules.content.models import TilmateTask
from app.modules.content.sync import sync_speaking
from app.modules.curriculum.models import Mission
from app.modules.curriculum.service import create_draft_from_mirror, publish
from app.modules.mission.runs import record_finish, record_start
from tests.content.fixtures import task
from tests.content.test_sync import StubClient

PHONE = "+77011234567"
UNIT_ONE = ["S-A1-FA-01", "S-A1-FA-02", "S-A1-FA-03", "S-A1-FA-04", "S-A1-FA-05"]


def tasks():
    family = [task(f"S-A1-FA-{i:02d}", theme="Family & people", type_ord=i) for i in range(1, 6)]
    food = [task(f"S-A1-FO-{i:02d}", theme="Food & drink", type_ord=i) for i in range(1, 6)]
    a2 = [task(f"S-A2-SP-{i:02d}", level="A2", theme="Sport", type_ord=i) for i in range(1, 6)]
    return family + food + a2


@pytest.fixture
async def curriculum(app):
    async with app.state.sessionmaker() as session:
        await sync_speaking(session, StubClient("s1", tasks()), now=app.state.clock())
        version = await create_draft_from_mirror(session, label="test", now=app.state.clock())
        await publish(session, version.id, now=app.state.clock())
    return version


async def missions_by_task(app):
    from app.modules.curriculum.models import Unit
    from app.modules.curriculum.service import published_version

    async with app.state.sessionmaker() as session:
        version = await published_version(session)
        query = select(Mission).join(Unit, Unit.id == Mission.unit_id).where(Unit.version_id == version.id)
        return {m.tilmate_task_id: m for m in (await session.scalars(query)).all()}


async def user(client, sender):
    await client.post("/v1/auth/otp/request", json={"phone": PHONE})
    data = (
        await client.post("/v1/auth/otp/verify", json={"phone": PHONE, "code": sender.last_code(PHONE)})
    ).json()["data"]
    return uuid.UUID(data["user"]["id"]), {"Authorization": f"Bearer {data['access_token']}"}


async def finish(app, user_id, mission):
    async with app.state.sessionmaker() as session:
        run_id = await record_start(
            session, user_id, mission.id, mission.tilmate_task_id, now=app.state.clock()
        )
        await record_finish(session, run_id, turns=4, covered=["p1"], total=3, now=app.state.clock())


async def test_new_learner_starts_at_the_first_mission(app, client, sender, curriculum):
    _, headers = await user(client, sender)

    response = await client.get("/v1/path?level=A1", headers=headers)

    path = response.json()["data"]
    assert path["level"] == "A1"
    assert [u["title_kk"] for u in path["units"]] == ["Отбасы және адамдар", "Тағам мен сусын"]
    first, second = path["units"]
    assert [m["state"] for m in first["missions"]] == ["now", "locked", "locked", "locked", "locked"]
    assert {m["state"] for m in second["missions"]} == {"locked"}
    assert first["missions"][-1]["kind"] == "checkpoint"
    assert path["next"]["task_id"] == "S-A1-FA-01"
    assert first["missions"][0]["title_en"] == "Title of S-A1-FA-01"
    assert first["missions"][0]["type_name_kk"] == "Қалада: жағдаят"


async def test_finished_missions_are_done_and_next_moves_on(app, client, sender, curriculum):
    user_id, headers = await user(client, sender)
    missions = await missions_by_task(app)
    await finish(app, user_id, missions["S-A1-FA-01"])
    await finish(app, user_id, missions["S-A1-FA-03"])

    path = (await client.get("/v1/path?level=A1", headers=headers)).json()["data"]

    states = [m["state"] for m in path["units"][0]["missions"]]
    assert states == ["done", "now", "done", "locked", "locked"]
    assert path["units"][0]["done"] == 2 and path["units"][0]["total"] == 5
    assert path["next"]["task_id"] == "S-A1-FA-02"


async def test_checkpoint_unlocks_the_next_unit(app, client, sender, curriculum):
    user_id, headers = await user(client, sender)
    missions = await missions_by_task(app)
    for task_id in UNIT_ONE:
        await finish(app, user_id, missions[task_id])

    path = (await client.get("/v1/path?level=A1", headers=headers)).json()["data"]

    second = path["units"][1]["missions"]
    assert [m["state"] for m in second][:2] == ["now", "locked"]
    assert path["next"]["id"] == second[0]["id"]


async def test_missions_open_strictly_in_order_even_after_the_checkpoint(app, client, sender, curriculum):
    user_id, headers = await user(client, sender)
    missions = await missions_by_task(app)
    await finish(app, user_id, missions["S-A1-FA-05"])

    path = (await client.get("/v1/path?level=A1", headers=headers)).json()["data"]

    assert path["next"]["task_id"] == "S-A1-FA-01"
    assert {m["state"] for m in path["units"][1]["missions"]} == {"locked"}


async def test_unfinished_run_does_not_count(app, client, sender, curriculum):
    user_id, headers = await user(client, sender)
    mission = (await missions_by_task(app))["S-A1-FA-01"]
    async with app.state.sessionmaker() as session:
        await record_start(session, user_id, mission.id, mission.tilmate_task_id, now=app.state.clock())

    path = (await client.get("/v1/path?level=A1", headers=headers)).json()["data"]

    assert path["units"][0]["missions"][0]["state"] == "now"


async def test_retired_tasks_drop_out_of_the_path(app, client, sender, curriculum):
    _, headers = await user(client, sender)
    async with app.state.sessionmaker() as session:
        retired = await session.get(TilmateTask, "S-A1-FA-02")
        retired.retired_at = app.state.clock()
        await session.commit()

    path = (await client.get("/v1/path?level=A1", headers=headers)).json()["data"]

    assert "S-A1-FA-02" not in [m["task_id"] for m in path["units"][0]["missions"]]


async def test_path_needs_sign_in_and_a_valid_level(client, sender, curriculum):
    assert (await client.get("/v1/path?level=A1")).status_code == 401
    _, headers = await user(client, sender)
    assert (await client.get("/v1/path?level=Z9", headers=headers)).json()["error"][
        "code"
    ] == "validation_error"


async def test_without_a_published_curriculum_the_path_is_empty(app, client, sender):
    _, headers = await user(client, sender)

    response = await client.get("/v1/path?level=A1", headers=headers)

    assert response.json()["data"] == {
        "level": "A1",
        "version": None,
        "units": [],
        "next": None,
        "detour": None,
    }


async def test_publishing_a_new_version_retires_the_old_one(app, curriculum):
    async with app.state.sessionmaker() as session:
        newer = await create_draft_from_mirror(session, label="v2", now=app.state.clock())
        await publish(session, newer.id, now=app.state.clock())
        from app.modules.curriculum.service import published_version

        assert (await published_version(session)).id == newer.id


async def retire(app, task_id):
    async with app.state.sessionmaker() as session:
        (await session.get(TilmateTask, task_id)).retired_at = app.state.clock()
        await session.commit()


async def test_a_retired_checkpoint_does_not_lock_the_path(app, client, sender, curriculum):
    user_id, headers = await user(client, sender)
    missions = await missions_by_task(app)
    await retire(app, "S-A1-FA-05")
    for task_id in UNIT_ONE[:-1]:
        await finish(app, user_id, missions[task_id])

    path = (await client.get("/v1/path?level=A1", headers=headers)).json()["data"]

    assert [m["state"] for m in path["units"][1]["missions"]][:1] == ["now"]


async def test_a_passed_checkpoint_that_is_retired_later_keeps_the_next_unit_open(
    app, client, sender, curriculum
):
    user_id, headers = await user(client, sender)
    missions = await missions_by_task(app)
    for task_id in UNIT_ONE:
        await finish(app, user_id, missions[task_id])
    await retire(app, "S-A1-FA-05")

    path = (await client.get("/v1/path?level=A1", headers=headers)).json()["data"]

    assert path["units"][1]["missions"][0]["state"] == "now"


async def test_progress_survives_a_new_curriculum_version(app, client, sender, curriculum):
    user_id, headers = await user(client, sender)
    await finish(app, user_id, (await missions_by_task(app))["S-A1-FA-01"])
    async with app.state.sessionmaker() as session:
        newer = await create_draft_from_mirror(session, label="v2", now=app.state.clock())
        await publish(session, newer.id, now=app.state.clock())

    path = (await client.get("/v1/path?level=A1", headers=headers)).json()["data"]

    assert path["version"] == "v2"
    assert path["units"][0]["missions"][0]["state"] == "done"


async def test_only_drafts_can_be_published(app, curriculum):
    from app.core.errors import AppError

    async with app.state.sessionmaker() as session:
        with pytest.raises(AppError, match="draft"):
            await publish(session, curriculum.id, now=app.state.clock())


async def test_an_empty_mirror_cannot_make_a_draft(app):
    from app.core.errors import AppError

    async with app.state.sessionmaker() as session:
        with pytest.raises(AppError, match="empty"):
            await create_draft_from_mirror(session, label="none", now=app.state.clock())
