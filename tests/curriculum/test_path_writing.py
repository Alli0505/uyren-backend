"""Writing missions on the path (docs/writing-v1.md)."""

import uuid

import pytest
from sqlalchemy.exc import IntegrityError

from app.modules.content.sync import sync_speaking
from app.modules.curriculum.models import WRITING, Mission
from app.modules.curriculum.service import create_draft_from_mirror, publish
from app.modules.writing.models import GRADED, OFF_TOPIC, WritingAttempt
from tests.comprehension.test_models import _unit
from tests.content.test_sync import StubClient
from tests.curriculum.test_path import user
from tests.curriculum.test_path_comprehension import FAMILY, FOOD, _answer, _items, _speak, _states
from tests.writing.helpers import seed_writing

KINDS = {"X-Uyren-Kinds": "writing"}


async def _publish(app, label="v1"):
    async with app.state.sessionmaker() as session:
        version = await create_draft_from_mirror(session, label=label, now=app.state.clock())
        await publish(session, version.id, now=app.state.clock())


async def _seed_writing(app):
    async with app.state.sessionmaker() as session:
        await seed_writing(session, app.state.clock())


@pytest.fixture
async def writing_path(app):
    async with app.state.sessionmaker() as session:
        await sync_speaking(session, StubClient("s1", FAMILY + FOOD), now=app.state.clock())
    await _items(app)
    await _seed_writing(app)
    await _publish(app)


async def _path(client, headers, kinds=True):
    extra = KINDS if kinds else {}
    return (await client.get("/v1/path?level=A1", headers={**headers, **extra})).json()["data"]


async def _write(app, user_id, task_id, status=GRADED, total=4.2):
    async with app.state.sessionmaker() as session:
        session.add(
            WritingAttempt(
                id=uuid.uuid4(),
                user_id=user_id,
                task_id=task_id,
                text="t",
                lang="ru",
                pasted_chars=0,
                status=status,
                word_count=30,
                total=total if status == GRADED else None,
                created_at=app.state.clock(),
                updated_at=app.state.clock(),
            )
        )
        await session.commit()


async def _through_reading(app, user_id):
    await _speak(app, user_id, "S-A1-FA-01")
    await _speak(app, user_id, "S-A1-FA-02")
    await _answer(app, user_id, "listening", "L-A1-01")
    await _speak(app, user_id, "S-A1-FA-03")
    await _speak(app, user_id, "S-A1-FA-04")
    await _answer(app, user_id, "reading", "R-A1-01")


async def test_path_without_header_has_no_writing_missions(client, sender, writing_path):
    _, headers = await user(client, sender)
    first = (await _path(client, headers, kinds=False))["units"][0]
    assert "writing" not in [m["kind"] for m in first["missions"]] and first["total"] == 7


async def test_path_with_header_shows_writing_now_after_reading(app, client, sender, writing_path):
    user_id, headers = await user(client, sender)
    await _through_reading(app, user_id)
    path = await _path(client, headers)
    first = path["units"][0]
    assert [m["kind"] for m in first["missions"]][-2:] == ["writing", "checkpoint"]
    assert _states(first)[-2:] == ["now", "locked"] and first["total"] == 8
    writing = first["missions"][-2]
    assert path["next"] == writing
    assert writing["writing_task_id"].startswith("W-A1-") and writing["task_id"] is None
    assert writing["words_min"] == 25 and writing["words_max"] == 40
    assert writing["type_name_ru"] and writing["title_en"] and writing["best_total"] is None


async def test_graded_attempt_makes_writing_done_with_best_total(app, client, sender, writing_path):
    user_id, headers = await user(client, sender)
    await _through_reading(app, user_id)
    task_id = (await _path(client, headers))["units"][0]["missions"][-2]["writing_task_id"]
    await _write(app, user_id, task_id, status=OFF_TOPIC)
    assert _states((await _path(client, headers))["units"][0])[-2] == "now"
    await _write(app, user_id, task_id, total=3.9)
    await _write(app, user_id, task_id, total=4.41)
    first = (await _path(client, headers))["units"][0]
    assert _states(first)[-2:] == ["done", "now"]
    assert first["missions"][-2]["best_total"] == 4.41


async def test_new_version_adding_writing_behind_progress_shows_it_open(app, client, sender):
    async with app.state.sessionmaker() as session:
        await sync_speaking(session, StubClient("s1", FAMILY + FOOD), now=app.state.clock())
    await _items(app)
    await _publish(app, "no-writing")
    user_id, headers = await user(client, sender)
    await _through_reading(app, user_id)
    await _speak(app, user_id, "S-A1-FA-05")
    await _speak(app, user_id, "S-A1-FO-01")
    await _seed_writing(app)
    await _publish(app, "with-writing")
    first, second = (await _path(client, headers))["units"]
    assert _states(first)[-2:] == ["open", "done"] and first["passed"] is True
    assert _states(second)[:2] == ["done", "now"]


async def test_check_constraint_rejects_writing_without_a_task(app):
    unit_id = await _unit(app)
    await _seed_writing(app)

    async def add(**fields):
        async with app.state.sessionmaker() as session:
            session.add(
                Mission(id=uuid.uuid4(), unit_id=unit_id, position=fields.pop("position", 1), **fields)
            )
            await session.commit()

    with pytest.raises(IntegrityError):
        await add(kind=WRITING)
    with pytest.raises(IntegrityError):
        await add(kind=WRITING, writing_task_id="W-A1-01", tilmate_task_id="S-A1-PL-01")
    with pytest.raises(IntegrityError):
        await add(kind="task", tilmate_task_id="S-A1-PL-01", writing_task_id="W-A1-01")
    await add(kind=WRITING, writing_task_id="W-A1-01")


async def test_sending_from_the_path_keeps_the_writing_mission(app, client, sender, writing_path):
    user_id, headers = await user(client, sender)
    writing = (await _path(client, headers))["units"][0]["missions"][-2]
    body = {
        "attempt_id": str(uuid.uuid4()),
        "text": "Hi Dias, I am sorry, my bus is late today. I can come at six o'clock.\nAsel",
        "lang": "kk",
        "mission_id": writing["id"],
    }
    sent = await client.post(f"/v1/writing/{writing['writing_task_id']}/attempts", json=body, headers=headers)
    async with app.state.sessionmaker() as session:
        attempt = await session.get(WritingAttempt, uuid.UUID(sent.json()["data"]["attempt_id"]))
        assert attempt is not None and str(attempt.mission_id) == writing["id"]
