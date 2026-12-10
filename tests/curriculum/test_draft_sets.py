from sqlalchemy import select

from app.core.errors import AppError
from app.modules.curriculum.models import Mission, Unit
from app.modules.curriculum.service import create_draft_from_mirror
from app.modules.library.models import LibraryItem
from tests.curriculum.sets_helpers import ORDER, ids, seed_content, seed_sets, set_missions


async def test_draft_makes_one_set_per_clip(app):
    await seed_sets(app, {"A1": 2})
    sets = await set_missions(app, "A1")
    assert len(sets) == 2
    assert all([m.kind for m in s] == ORDER for s in sets)
    assert [s[0].library_id for s in sets] == ids("A1", 2)["listening"]
    async with app.state.sessionmaker() as session:
        units = (await session.scalars(select(Unit).order_by(Unit.position))).all()
    assert [u.theme for u in units] == ["Title L-A1-01", "Title L-A1-02"]
    assert units[0].title_kk == units[0].title_ru == "Title L-A1-01"
    assert units[0].can_do_kk == ""


async def test_draft_without_clips_has_no_units_for_that_level(app):
    await seed_content(app, {"A1": 1, "A2": 1})
    async with app.state.sessionmaker() as session:
        await session.delete(await session.get(LibraryItem, ("listening", "L-A2-01")))
        await session.commit()
        await create_draft_from_mirror(session, label="t", now=app.state.clock())
    async with app.state.sessionmaker() as session:
        levels = (await session.scalars(select(Unit.level))).all()
    assert levels == ["A1"]


async def test_retired_items_are_not_placed(app):
    await seed_content(app, {"A1": 1})
    async with app.state.sessionmaker() as session:
        item = await session.get(LibraryItem, ("reading", "R-A1-001"))
        item.retired_at = app.state.clock()
        await session.commit()
        await create_draft_from_mirror(session, label="t", now=app.state.clock())
    async with app.state.sessionmaker() as session:
        texts = (await session.scalars(select(Mission.library_id).where(Mission.kind == "reading"))).all()
    assert sorted(texts) == ["R-A1-002", "R-A1-003"]


async def test_without_any_clip_there_is_no_draft(app):
    async with app.state.sessionmaker() as session:
        try:
            await create_draft_from_mirror(session, label="t", now=app.state.clock())
        except AppError as error:
            assert error.code == "content_empty"
        else:
            raise AssertionError("expected content_empty")
