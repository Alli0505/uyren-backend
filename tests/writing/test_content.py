import pytest
from sqlalchemy import select

from app.modules.content.sync import SyncRefused
from app.modules.content.writing_models import WritingReference, WritingTask
from app.modules.content.writing_sync import load_fixture, sync_writing
from tests.writing.helpers import task_row


class FakeWritingSource:
    def __init__(self, version: str, rows: list[dict]) -> None:
        self.version, self.rows = version, rows

    async def writing_version(self) -> str:
        return self.version

    async def writing_tasks(self, published_only: bool = False) -> list[dict]:
        return [r for r in self.rows if not published_only or r["status"] == "published"]

    async def writing_models(self) -> list[dict]:
        return [
            {"id": r["id"], "model_answer": f"Model {r['id']}", "model_words": 2, "model_notes": []}
            for r in self.rows
        ]

    async def writing_reference(self) -> dict:
        return {"criteria": [{"criterion": "content"}], "rubric": [{"code": "C1"}], "bands": [{"band": "at"}]}


def _rows(n: int) -> list[dict]:
    return [task_row(f"W-A1-{i:02d}") for i in range(1, n + 1)]


async def _tasks(app) -> dict[str, WritingTask]:
    async with app.state.sessionmaker() as session:
        return {t.id: t for t in (await session.scalars(select(WritingTask))).all()}


async def test_fixture_loads_tasks_models_and_reference(app):
    async with app.state.sessionmaker() as session:
        result = await load_fixture(session, app.state.clock(), published_only=False)
        assert result.added == 20
        task = await session.get(WritingTask, "W-A1-01")
        assert task is not None and task.payload["words_min"] == 25 and task.model["model_answer"]
        ref = await session.get(WritingReference, "writing")
        assert ref is not None and len(ref.rubric) == 20
        assert {r["code"] for r in ref.rubric if r["kind"] == "M"} == {
            "C1",
            "C5",
            "O5",
            "V2",
            "V3",
            "G2",
            "G3",
            "G4",
        }
        assert [b["min_total"] for b in ref.bands] == [5.4, 4.5, 3.6, 0]


async def test_fixture_is_refused_when_published_only(app):
    async with app.state.sessionmaker() as session:
        with pytest.raises(SyncRefused):
            await load_fixture(session, app.state.clock(), published_only=True)
    assert await _tasks(app) == {}


async def test_sync_stores_tasks_with_their_models(app):
    async with app.state.sessionmaker() as session:
        result = await sync_writing(session, FakeWritingSource("w1", _rows(3)), app.state.clock())
    assert (result.changed, result.added) == (True, 3)
    tasks = await _tasks(app)
    assert tasks["W-A1-02"].model == {
        "id": "W-A1-02",
        "model_answer": "Model W-A1-02",
        "model_words": 2,
        "model_notes": [],
    }
    assert tasks["W-A1-02"].source_version == "w1"


async def test_sync_retires_missing_tasks_and_refuses_mass_retire(app):
    async with app.state.sessionmaker() as session:
        await sync_writing(session, FakeWritingSource("w1", _rows(10)), app.state.clock())
        result = await sync_writing(session, FakeWritingSource("w2", _rows(9)), app.state.clock())
        assert result.retired == 1
        with pytest.raises(SyncRefused):
            await sync_writing(session, FakeWritingSource("w3", _rows(7)), app.state.clock())
    tasks = await _tasks(app)
    assert sum(t.retired_at is None for t in tasks.values()) == 9


async def test_sync_skips_when_version_unchanged(app):
    async with app.state.sessionmaker() as session:
        await sync_writing(session, FakeWritingSource("w1", _rows(2)), app.state.clock())
        again = await sync_writing(session, FakeWritingSource("w1", _rows(5)), app.state.clock())
    assert again.changed is False
    assert len(await _tasks(app)) == 2
