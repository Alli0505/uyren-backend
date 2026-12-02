"""Listening and reading missions on the path (docs/listening-reading-v1.md)."""

import pytest
from sqlalchemy import select

from app.modules.comprehension.models import ComprehensionRun
from app.modules.content.sync import sync_speaking
from app.modules.curriculum.models import Mission
from app.modules.curriculum.service import create_draft_from_mirror, publish
from app.modules.library.models import LibraryItem
from app.modules.mission.runs import record_finish, record_start
from tests.comprehension.helpers import listening_row, reading_row, seed_items
from tests.content.fixtures import task
from tests.content.test_sync import StubClient
from tests.curriculum.test_path import user

# Unit 1 (Family): t1 t2 L t3 t4 R cp5 · Unit 2 (Food): t1 t2 L t3 t4 R cp5
FAMILY = [task(f"S-A1-FA-{i:02d}", theme="Family & people", type_ord=i) for i in range(1, 6)]
FOOD = [task(f"S-A1-FO-{i:02d}", theme="Food & drink", type_ord=i) for i in range(1, 6)]


async def _publish(app, label="v1"):
    async with app.state.sessionmaker() as session:
        version = await create_draft_from_mirror(session, label=label, now=app.state.clock())
        await publish(session, version.id, now=app.state.clock())


async def _items(app):
    await seed_items(app, "listening", [listening_row("L-A1-01"), listening_row("L-A1-02")])
    await seed_items(app, "reading", [reading_row("R-A1-01", level="A1"), reading_row("R-A1-02", level="A1")])


@pytest.fixture
async def mixed_path(app):
    async with app.state.sessionmaker() as session:
        await sync_speaking(session, StubClient("s1", FAMILY + FOOD), now=app.state.clock())
    await _items(app)
    await _publish(app)


async def _speak(app, user_id, task_id):
    async with app.state.sessionmaker() as session:
        run_id = await record_start(session, user_id, None, task_id, now=app.state.clock())
        await record_finish(session, run_id, turns=4, covered=["p1"], total=3, now=app.state.clock())


async def _answer(app, user_id, source, item_id):
    async with app.state.sessionmaker() as session:
        session.add(
            ComprehensionRun(
                user_id=user_id,
                source=source,
                item_id=item_id,
                answers={},
                correct=1,
                total=3,
                item_hash="h",
                finished_at=app.state.clock(),
            )
        )
        await session.commit()


async def _path(client, headers):
    return (await client.get("/v1/path?level=A1", headers=headers)).json()["data"]


def _states(unit):
    return [m["state"] for m in unit["missions"]]


async def test_listening_mission_is_now_after_two_done(app, client, sender, mixed_path):
    user_id, headers = await user(client, sender)
    await _speak(app, user_id, "S-A1-FA-01")
    await _speak(app, user_id, "S-A1-FA-02")
    path = await _path(client, headers)
    first = path["units"][0]
    assert [m["kind"] for m in first["missions"]] == [
        "task",
        "task",
        "listening",
        "task",
        "task",
        "reading",
        "checkpoint",
    ]
    assert _states(first) == ["done", "done", "now", "locked", "locked", "locked", "locked"]
    assert path["next"]["kind"] == "listening" and path["next"]["item_id"] == "L-A1-01"


async def test_finishing_it_moves_now_on(app, client, sender, mixed_path):
    user_id, headers = await user(client, sender)
    await _speak(app, user_id, "S-A1-FA-01")
    await _speak(app, user_id, "S-A1-FA-02")
    await _answer(app, user_id, "listening", "L-A1-01")
    first = (await _path(client, headers))["units"][0]
    assert _states(first)[:4] == ["done", "done", "done", "now"]
    assert first["done"] == 3 and first["total"] == 7


async def test_inserted_missions_before_the_furthest_done_are_open(app, client, sender):
    # A learner went through unit 1 and started unit 2 on a speaking-only version …
    async with app.state.sessionmaker() as session:
        await sync_speaking(session, StubClient("s1", FAMILY + FOOD), now=app.state.clock())
    await _publish(app, "speaking-only")
    user_id, headers = await user(client, sender)
    for t in FAMILY + FOOD[:3]:
        await _speak(app, user_id, t["id"])
    # … then a version with listening and reading is published.
    await _items(app)
    await _publish(app, "with-comprehension")
    first, second = (await _path(client, headers))["units"]
    assert _states(first) == ["done", "done", "open", "done", "done", "open", "done"]
    assert _states(second) == ["done", "done", "open", "done", "now", "locked", "locked"]


async def test_unit_still_passes_by_its_checkpoint(app, client, sender, mixed_path):
    user_id, headers = await user(client, sender)
    for t in FAMILY:
        await _speak(app, user_id, t["id"])
    first, second = (await _path(client, headers))["units"]
    assert first["passed"] is True
    assert _states(second)[0] == "now"


async def test_retired_item_leaves_the_path(app, client, sender, mixed_path):
    _, headers = await user(client, sender)
    async with app.state.sessionmaker() as session:
        item = await session.get(LibraryItem, ("listening", "L-A1-01"))
        item.retired_at = app.state.clock()
        await session.commit()
    first = (await _path(client, headers))["units"][0]
    assert "listening" not in [m["kind"] for m in first["missions"]] and first["total"] == 6


async def test_view_fields_and_kk_title_falls_back_to_ru(app, client, sender, mixed_path):
    _, headers = await user(client, sender)
    missions = (await _path(client, headers))["units"][0]["missions"]
    listening, reading = missions[2], missions[5]
    async with app.state.sessionmaker() as session:
        mission_id = await session.scalar(select(Mission.id).where(Mission.library_id == "L-A1-01"))
    assert listening == {
        "id": str(mission_id),
        "task_id": None,
        "kind": "listening",
        "state": "locked",
        "source": "listening",
        "item_id": "L-A1-01",
        "title_en": "Title L-A1-01",
        "title_kk": "Заголовок L-A1-01",
        "title_ru": "Заголовок L-A1-01",
        "genre": "phone_call",
        "n_questions": 3,
        "type_name_kk": "Тыңдау",
        "type_name_ru": "Аудирование",
    }
    assert (reading["type_name_kk"], reading["type_name_ru"], reading["n_questions"]) == ("Оқу", "Чтение", 2)


async def test_a_learner_with_nothing_done_starts_at_the_first_mission(app, client, sender, mixed_path):
    _, headers = await user(client, sender)
    first = (await _path(client, headers))["units"][0]
    assert _states(first) == ["now"] + ["locked"] * 6


async def test_a_retired_checkpoint_passes_by_the_last_speaking_mission(app, client, sender, mixed_path):
    from app.modules.content.models import TilmateTask

    user_id, headers = await user(client, sender)
    for t in FAMILY[:-1]:
        await _speak(app, user_id, t["id"])
    async with app.state.sessionmaker() as session:
        (await session.get(TilmateTask, FAMILY[-1]["id"])).retired_at = app.state.clock()
        await session.commit()
    await _speak(app, user_id, FOOD[0]["id"])  # already on into unit 2
    first, second = (await _path(client, headers))["units"]
    # The reading mission now sits last in unit 1, but it never decides whether the unit is passed.
    assert first["missions"][-1]["kind"] == "reading"
    assert first["passed"] is True
    assert _states(first)[-1] == "open"
    assert _states(second)[:2] == ["done", "now"]
