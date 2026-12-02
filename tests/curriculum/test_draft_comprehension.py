from sqlalchemy import select

from app.modules.content.sync import sync_speaking
from app.modules.curriculum.models import Mission
from app.modules.curriculum.service import create_draft_from_mirror
from tests.comprehension.helpers import listening_row, reading_row, seed_items
from tests.content.fixtures import task
from tests.content.test_sync import StubClient
from tests.practice.helpers import seed_words, word_row


async def test_draft_writes_library_missions(app):
    async with app.state.sessionmaker() as session:
        tasks = [task(f"S-A1-FO-{i:02}", theme="Food & drink", type_ord=i) for i in range(1, 6)]
        await sync_speaking(session, StubClient("s1", tasks), now=app.state.clock())
    await seed_words(
        app, [word_row("w-apple", "apple", level="A1"), word_row("w-ball", "ball", "Sport", "A1")]
    )
    await seed_items(
        app,
        "listening",
        [
            listening_row("L-A1-01", text="I like football."),
            listening_row("L-A1-02", text="Buy some apples."),
        ],
    )
    await seed_items(app, "reading", [reading_row("R-A1-01", level="A1")])
    async with app.state.sessionmaker() as session:
        version = await create_draft_from_mirror(session, label="t", now=app.state.clock())
    async with app.state.sessionmaker() as session:
        missions = (await session.scalars(select(Mission).order_by(Mission.position))).all()
    assert [m.kind for m in missions] == [
        "task",
        "task",
        "listening",
        "task",
        "task",
        "reading",
        "checkpoint",
    ]
    listening = missions[2]
    assert (listening.library_source, listening.library_id, listening.tilmate_task_id) == (
        "listening",
        "L-A1-02",  # "apples" fits Food & drink
        None,
    )
    assert missions[5].library_id == "R-A1-01"
    assert version.id is not None


async def test_retired_items_are_not_placed(app):
    from app.modules.library.models import LibraryItem

    async with app.state.sessionmaker() as session:
        tasks = [task(f"S-A1-FO-{i:02}", theme="Food & drink", type_ord=i) for i in range(1, 6)]
        await sync_speaking(session, StubClient("s1", tasks), now=app.state.clock())
    await seed_items(app, "listening", [listening_row("L-A1-01")])
    async with app.state.sessionmaker() as session:
        item = await session.get(LibraryItem, ("listening", "L-A1-01"))
        item.retired_at = app.state.clock()
        await session.commit()
        await create_draft_from_mirror(session, label="t", now=app.state.clock())
    async with app.state.sessionmaker() as session:
        kinds = (await session.scalars(select(Mission.kind))).all()
    assert "listening" not in kinds
