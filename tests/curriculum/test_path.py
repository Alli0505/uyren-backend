import uuid

import pytest
from sqlalchemy import select

from app.core.errors import AppError
from app.modules.content.models import TilmateTask
from app.modules.curriculum.models import Mission, Unit
from app.modules.curriculum.service import create_draft_from_mirror, publish, published_version
from app.modules.mission.runs import record_start
from tests.curriculum.done_helpers import done, done_all, make_ordered
from tests.curriculum.sets_helpers import seed_sets, set_missions
from tests.sign_in import tokens_for

KINDS = {"X-Uyren-Kinds": "writing"}


@pytest.fixture
async def curriculum(app):
    return await seed_sets(app, {"A1": 2})


async def user(client):
    data = await tokens_for(client)
    return uuid.UUID(data["user"]["id"]), {"Authorization": f"Bearer {data['access_token']}"}


async def missions_by_task(app):
    """The published version's speaking missions by task id."""
    async with app.state.sessionmaker() as session:
        version = await published_version(session)
        query = select(Mission).join(Unit, Unit.id == Mission.unit_id).where(Unit.version_id == version.id)
        return {m.tilmate_task_id: m for m in (await session.scalars(query)).all() if m.tilmate_task_id}


async def get_path(client, headers):
    return (await client.get("/v1/path?level=A1", headers={**headers, **KINDS})).json()["data"]


def states(unit):
    return [m["state"] for m in unit["missions"]]


async def retire(app, task_id):
    async with app.state.sessionmaker() as session:
        (await session.get(TilmateTask, task_id)).retired_at = app.state.clock()
        await session.commit()


async def test_new_learner_starts_at_the_first_mission(app, client, curriculum):
    _, headers = await user(client)
    first_set, _ = await set_missions(app)

    response = await client.get("/v1/path?level=A1", headers={**headers, **KINDS})

    path = response.json()["data"]
    assert path["level"] == "A1"
    assert [u["title_kk"] for u in path["units"]] == ["Title L-A1-01", "Title L-A1-02"]
    first, second = path["units"]
    assert states(first) == ["now"] + ["locked"] * 9
    assert set(states(second)) == {"locked"}
    assert "checkpoint" not in [m["kind"] for u in path["units"] for m in u["missions"]]
    assert path["next"]["item_id"] == "L-A1-01"
    # A round goes read, write, speak: speaking is the fourth step.
    speaking = first["missions"][3]
    assert speaking["task_id"] == first_set[3].tilmate_task_id
    assert speaking["title_en"] == f"Title of {speaking['task_id']}"
    assert speaking["type_name_kk"] == "Қалада: жағдаят"


async def test_finished_missions_are_done_and_next_moves_on(app, client, curriculum):
    user_id, headers = await user(client)
    first, _ = await set_missions(app)
    await done(app, user_id, first[0])
    await done(app, user_id, first[2])

    path = await get_path(client, headers)

    assert states(path["units"][0]) == ["done", "now", "done"] + ["locked"] * 7
    assert path["units"][0]["done"] == 2 and path["units"][0]["total"] == 10
    assert path["next"]["id"] == str(first[1].id)


async def test_the_next_set_opens_only_once_every_mission_is_done(app, client, curriculum, monkeypatch):
    user_id, headers = await user(client)
    await make_ordered(app, user_id, monkeypatch)
    first, second = await set_missions(app)
    await done_all(app, user_id, first[:-1])
    assert set(states((await get_path(client, headers))["units"][1])) == {"locked"}

    await done(app, user_id, first[-1])

    path = await get_path(client, headers)
    assert states(path["units"][1])[:2] == ["now", "locked"]
    assert path["next"]["id"] == str(second[0].id)


async def test_a_mission_done_out_of_order_waits_for_its_turn_behind_the_others(app, client, curriculum):
    user_id, headers = await user(client)
    first, _ = await set_missions(app)
    await done(app, user_id, first[-1])

    path = await get_path(client, headers)

    assert states(path["units"][0]) == ["now"] + ["locked"] * 8 + ["done"]
    assert path["next"]["id"] == str(first[0].id)
    assert set(states(path["units"][1])) == {"locked"}


async def test_unfinished_run_does_not_count(app, client, curriculum):
    user_id, headers = await user(client)
    first, _ = await set_missions(app)
    await done_all(app, user_id, first[:3])
    speaking = first[3]
    async with app.state.sessionmaker() as session:
        await record_start(session, user_id, speaking.id, speaking.tilmate_task_id, now=app.state.clock())

    path = await get_path(client, headers)

    assert path["units"][0]["missions"][3]["state"] == "now"


async def test_retired_tasks_drop_out_of_the_path(app, client, curriculum):
    _, headers = await user(client)
    first, _ = await set_missions(app)
    await retire(app, first[3].tilmate_task_id)

    path = await get_path(client, headers)

    assert first[3].tilmate_task_id not in [m["task_id"] for m in path["units"][0]["missions"]]
    assert path["units"][0]["total"] == 9


async def test_path_needs_sign_in_and_a_valid_level(client, curriculum):
    assert (await client.get("/v1/path?level=A1")).status_code == 401
    _, headers = await user(client)
    assert (await client.get("/v1/path?level=Z9", headers=headers)).json()["error"][
        "code"
    ] == "validation_error"


async def test_without_a_published_curriculum_the_path_is_empty(app, client):
    _, headers = await user(client)

    response = await client.get("/v1/path?level=A1", headers=headers)

    assert response.json()["data"] == {
        "level": "A1",
        "version": None,
        "units": [],
        "next": None,
        "done": 0,
        "total": 0,
        "detour": None,
        "learner_level": {"level": None, "source": None, "updated_at": None},
    }


async def test_publishing_a_new_version_retires_the_old_one(app, curriculum):
    async with app.state.sessionmaker() as session:
        newer = await create_draft_from_mirror(session, label="v2", now=app.state.clock())
        await publish(session, newer.id, now=app.state.clock())

        assert (await published_version(session)).id == newer.id


async def test_a_retired_mission_does_not_block_a_pass(app, client, curriculum, monkeypatch):
    user_id, headers = await user(client)
    await make_ordered(app, user_id, monkeypatch)
    first, _ = await set_missions(app)
    await retire(app, first[3].tilmate_task_id)
    await done_all(app, user_id, first[:3] + first[4:])

    path = await get_path(client, headers)

    assert path["units"][0]["passed"] is True
    assert states(path["units"][1])[:1] == ["now"]


async def test_a_passed_set_whose_mission_is_retired_later_keeps_the_next_set_open(
    app, client, curriculum, monkeypatch
):
    user_id, headers = await user(client)
    await make_ordered(app, user_id, monkeypatch)
    first, _ = await set_missions(app)
    await done_all(app, user_id, first)
    await retire(app, first[-1].tilmate_task_id)

    path = await get_path(client, headers)

    assert path["units"][1]["missions"][0]["state"] == "now"


async def test_progress_survives_a_new_curriculum_version(app, client, curriculum):
    user_id, headers = await user(client)
    first, _ = await set_missions(app)
    await done(app, user_id, first[0])
    async with app.state.sessionmaker() as session:
        newer = await create_draft_from_mirror(session, label="v2", now=app.state.clock())
        await publish(session, newer.id, now=app.state.clock())

    path = await get_path(client, headers)

    assert path["version"] == "v2"
    assert path["units"][0]["missions"][0]["state"] == "done"


async def test_only_drafts_can_be_published(app, curriculum):
    async with app.state.sessionmaker() as session:
        with pytest.raises(AppError, match="draft"):
            await publish(session, curriculum.id, now=app.state.clock())


async def test_an_empty_mirror_cannot_make_a_draft(app):
    async with app.state.sessionmaker() as session:
        with pytest.raises(AppError) as error:
            await create_draft_from_mirror(session, label="none", now=app.state.clock())

    assert error.value.code == "content_empty"
