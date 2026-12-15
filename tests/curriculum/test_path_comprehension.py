"""Listening and reading missions on the path (docs/listening-reading-v1.md, docs/daily-sets-v1.md)."""

import pytest
from sqlalchemy import select

from app.modules.curriculum.models import WRITING, Mission
from app.modules.library.models import LibraryItem
from tests.curriculum.done_helpers import done, done_all, make_ordered
from tests.curriculum.sets_helpers import seed_sets, set_missions
from tests.curriculum.test_path import user

# Without `X-Uyren-Kinds: writing` a set shows seven missions.
KINDS = ["listening", "reading", "task", "reading", "task", "reading", "task"]


@pytest.fixture
async def mixed_path(app):
    await seed_sets(app, {"A1": 2})


async def _shown(app):
    """The missions of each set as a path without writing shows them."""
    return [[m for m in missions if m.kind != WRITING] for missions in await set_missions(app)]


async def _path(client, headers):
    return (await client.get("/v1/path?level=A1", headers=headers)).json()["data"]


def _states(unit):
    return [m["state"] for m in unit["missions"]]


async def test_a_set_opens_with_its_listening_clip(app, client, mixed_path):
    _, headers = await user(client)
    path = await _path(client, headers)
    first = path["units"][0]
    assert [m["kind"] for m in first["missions"]] == KINDS
    assert path["next"]["kind"] == "listening" and path["next"]["item_id"] == "L-A1-01"


async def test_finishing_it_moves_now_on(app, client, mixed_path):
    user_id, headers = await user(client)
    first, _ = await _shown(app)
    await done(app, user_id, first[0])
    first_unit = (await _path(client, headers))["units"][0]
    assert _states(first_unit)[:3] == ["done", "now", "locked"]
    assert first_unit["done"] == 1 and first_unit["total"] == 7


async def test_listening_and_reading_count_toward_a_pass(app, client, mixed_path, monkeypatch):
    user_id, headers = await user(client)
    await make_ordered(app, user_id, monkeypatch)
    first, _ = await _shown(app)
    await done_all(app, user_id, [m for m in first if m.kind == "task"])
    first_unit, second = (await _path(client, headers))["units"]
    assert first_unit["passed"] is False and set(_states(second)) == {"locked"}

    await done_all(app, user_id, [m for m in first if m.kind != "task"])

    first_unit, second = (await _path(client, headers))["units"]
    assert first_unit["passed"] is True
    assert _states(second)[0] == "now"


async def test_retired_item_leaves_the_path(app, client, mixed_path):
    _, headers = await user(client)
    await _retire_clip(app, "L-A1-01")
    first = (await _path(client, headers))["units"][0]
    assert "listening" not in [m["kind"] for m in first["missions"]] and first["total"] == 6


async def test_view_fields_and_kk_title_falls_back_to_ru(app, client, mixed_path):
    _, headers = await user(client)
    missions = (await _path(client, headers))["units"][0]["missions"]
    listening, reading = missions[0], missions[1]
    async with app.state.sessionmaker() as session:
        mission_id = await session.scalar(select(Mission.id).where(Mission.library_id == "L-A1-01"))
    assert listening == {
        "id": str(mission_id),
        "task_id": None,
        "kind": "listening",
        "state": "now",
        "source": "listening",
        "item_id": "L-A1-01",
        "title_en": "Title L-A1-01",
        "title_kk": "Заголовок L-A1-01",
        "title_ru": "Заголовок L-A1-01",
        "genre": "phone_call",
        "n_questions": 3,
        "duration_ms": None,
        "type_name_kk": "Тыңдау",
        "type_name_ru": "Аудирование",
        "type_name_en": "Listening",
        "last_result": None,
        "round": None,
        "done_at": None,
    }
    assert (reading["type_name_kk"], reading["type_name_ru"], reading["n_questions"]) == ("Оқу", "Чтение", 2)


async def test_a_learner_with_nothing_done_starts_at_the_first_mission(app, client, mixed_path):
    _, headers = await user(client)
    first = (await _path(client, headers))["units"][0]
    assert _states(first) == ["now"] + ["locked"] * 6


async def test_a_retired_clip_does_not_block_a_pass(app, client, mixed_path, monkeypatch):
    user_id, headers = await user(client)
    await make_ordered(app, user_id, monkeypatch)
    first, _ = await _shown(app)
    await _retire_clip(app, "L-A1-01")
    await done_all(app, user_id, first[1:])
    first_unit, second = (await _path(client, headers))["units"]
    assert first_unit["passed"] is True
    assert _states(second)[0] == "now"


async def _retire_clip(app, item_id):
    async with app.state.sessionmaker() as session:
        item = await session.get(LibraryItem, ("listening", item_id))
        item.retired_at = app.state.clock()
        await session.commit()
