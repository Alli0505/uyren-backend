import pytest
from sqlalchemy import select

from app.modules.content.models import TilmateTask
from app.modules.content.sync import SyncRefused, sync_speaking
from tests.content.fixtures import task


class StubClient:
    def __init__(self, version, rows):
        self.version, self.rows, self.downloads = version, rows, 0

    async def speaking_version(self):
        return self.version

    async def speaking_tasks(self, published_only=False):
        self.downloads += 1
        return [r for r in self.rows if not published_only or r["status"] == "published"]


async def all_tasks(app):
    async with app.state.sessionmaker() as session:
        return {t.id: t for t in (await session.scalars(select(TilmateTask))).all()}


async def test_first_sync_stores_every_task(app):
    client = StubClient(
        "s1", [task("S-A1-PL-01"), task("S-A2-EX-01", level="A2", type_="experience", type_ord=5)]
    )

    async with app.state.sessionmaker() as session:
        result = await sync_speaking(session, client, now=app.state.clock())

    assert (result.changed, result.added, result.updated, result.retired) == (True, 2, 0, 0)
    stored = await all_tasks(app)
    assert stored["S-A2-EX-01"].level == "A2" and stored["S-A2-EX-01"].type_ord == 5
    assert stored["S-A1-PL-01"].payload["points_en"][0] == "say hello"
    assert stored["S-A1-PL-01"].source_version == "s1"


async def test_same_version_downloads_nothing(app):
    client = StubClient("s1", [task("S-A1-PL-01")])
    async with app.state.sessionmaker() as session:
        await sync_speaking(session, client, now=app.state.clock())
        result = await sync_speaking(session, client, now=app.state.clock())

    assert result.changed is False
    assert client.downloads == 1


async def test_new_version_updates_and_retires_missing_tasks(app):
    async with app.state.sessionmaker() as session:
        await sync_speaking(
            session, StubClient("s1", [task("S-A1-PL-01"), task("S-A1-PL-02")]), now=app.state.clock()
        )
        changed = task("S-A1-PL-01", title_en="At the new café")
        result = await sync_speaking(
            session, StubClient("s2", [changed, task("S-A1-PL-03")]), now=app.state.clock(), force=True
        )

    assert (result.added, result.updated, result.retired) == (1, 1, 1)
    stored = await all_tasks(app)
    assert stored["S-A1-PL-01"].title == "At the new café"
    assert stored["S-A1-PL-02"].retired_at is not None
    assert stored["S-A1-PL-03"].retired_at is None


async def test_a_task_that_comes_back_is_unretired(app):
    async with app.state.sessionmaker() as session:
        await sync_speaking(session, StubClient("s1", [task("S-A1-PL-01")]), now=app.state.clock())
        await sync_speaking(
            session, StubClient("s2", [task("S-A1-PL-09")]), now=app.state.clock(), force=True
        )
        await sync_speaking(
            session, StubClient("s3", [task("S-A1-PL-01")]), now=app.state.clock(), force=True
        )

    assert (await all_tasks(app))["S-A1-PL-01"].retired_at is None


async def test_published_only_mirrors_only_published_tasks(app):
    client = StubClient("s1", [task("S-A1-PL-01"), task("S-A1-PL-02", status="published")])
    async with app.state.sessionmaker() as session:
        result = await sync_speaking(session, client, now=app.state.clock(), published_only=True)

    assert result.added == 1
    assert list(await all_tasks(app)) == ["S-A1-PL-02"]


async def test_an_empty_answer_never_retires_the_mirror(app):
    async with app.state.sessionmaker() as session:
        await sync_speaking(session, StubClient("s1", [task("S-A1-PL-01")]), now=app.state.clock())
        with pytest.raises(SyncRefused, match="empty"):
            await sync_speaking(session, StubClient("s2", []), now=app.state.clock())

    assert (await all_tasks(app))["S-A1-PL-01"].retired_at is None


async def test_retiring_more_than_a_fifth_is_refused_unless_forced(app):
    rows = [task(f"S-A1-PL-{i:02d}") for i in range(10)]
    async with app.state.sessionmaker() as session:
        await sync_speaking(session, StubClient("s1", rows), now=app.state.clock())
        with pytest.raises(SyncRefused, match="retire 3 of 10"):
            await sync_speaking(session, StubClient("s2", rows[:7]), now=app.state.clock())
        result = await sync_speaking(session, StubClient("s2", rows[:7]), now=app.state.clock(), force=True)

    assert result.retired == 3
