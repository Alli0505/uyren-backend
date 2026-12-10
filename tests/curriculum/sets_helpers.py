"""A small published curriculum of daily sets for tests: clips, texts, speaking and writing tasks."""

from datetime import datetime

from sqlalchemy import select

from app.modules.content.sync import sync_speaking
from app.modules.content.writing_models import WritingTask
from app.modules.curriculum.models import CurriculumVersion, Mission, Unit
from app.modules.curriculum.service import create_draft_from_mirror, publish
from tests.comprehension.helpers import listening_row, reading_row, seed_items
from tests.content.fixtures import task
from tests.content.test_sync import StubClient
from tests.writing.helpers import task_row

# The order of a set's ten missions.
ORDER = ["listening", *["reading", "task", "writing"] * 3]


def ids(level: str, sets: int) -> dict[str, list[str]]:
    """Content ids of a level with `sets` sets: one clip and three of each other kind per set."""
    n = sets * 3
    return {
        "listening": [f"L-{level}-{i:02d}" for i in range(1, sets + 1)],
        "reading": [f"R-{level}-{i:03d}" for i in range(1, n + 1)],
        "task": [f"S-{level}-FO-{i:02d}" for i in range(1, n + 1)],
        "writing": [f"W-{level}-{i:02d}" for i in range(1, n + 1)],
    }


async def seed_content(app, levels: dict[str, int], speaking: bool = True) -> None:
    """Live content for `levels` (level → sets), in one go: the speaking sync replaces the mirror."""
    now: datetime = app.state.clock()
    tasks = []
    for level, sets in levels.items():
        content = ids(level, sets)
        await seed_items(app, "listening", [listening_row(i, level=level) for i in content["listening"]])
        await seed_items(app, "reading", [reading_row(i, level=level) for i in content["reading"]])
        tasks += [task(i, level=level, type_ord=1) for i in content["task"]]
        async with app.state.sessionmaker() as session:
            for writing_id in content["writing"]:
                row = task_row(writing_id, level=level)
                await session.merge(
                    WritingTask(
                        id=writing_id,
                        level=level,
                        type=row["type"],
                        type_ord=row["type_ord"],
                        title=row["title_en"],
                        status="published",
                        payload=row,
                        model=None,
                        source_version="t",
                        synced_at=now,
                    )
                )
            await session.commit()
    if speaking and tasks:
        async with app.state.sessionmaker() as session:
            await sync_speaking(session, StubClient("s1", tasks), now=now)


async def publish_sets(app, label: str = "sets") -> CurriculumVersion:
    async with app.state.sessionmaker() as session:
        version = await create_draft_from_mirror(session, label=label, now=app.state.clock())
        await publish(session, version.id, now=app.state.clock())
    return version


async def seed_sets(app, levels: dict[str, int] | None = None, speaking: bool = True) -> CurriculumVersion:
    await seed_content(app, levels or {"A1": 2}, speaking)
    return await publish_sets(app)


async def set_missions(app, level: str = "A1") -> list[list[Mission]]:
    """The published version's missions of `level`, set by set, in order."""
    async with app.state.sessionmaker() as session:
        rows = (
            await session.execute(
                select(Unit, Mission)
                .join(Mission, Mission.unit_id == Unit.id)
                .join(CurriculumVersion, CurriculumVersion.id == Unit.version_id)
                .where(CurriculumVersion.status == "published", Unit.level == level)
                .order_by(Unit.position, Mission.position)
            )
        ).all()
    sets: dict[int, list[Mission]] = {}
    for unit, mission in rows:
        sets.setdefault(unit.position, []).append(mission)
    return [sets[position] for position in sorted(sets)]
