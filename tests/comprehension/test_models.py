import uuid

import pytest
from sqlalchemy.exc import IntegrityError

from app.modules.comprehension.models import ComprehensionRun
from app.modules.content.sync import sync_speaking
from app.modules.curriculum.models import LISTENING, READING, CurriculumVersion, Mission, Unit
from tests.comprehension.helpers import listening_row, reading_row, seed_items
from tests.content.fixtures import task
from tests.content.test_sync import StubClient
from tests.practice.helpers import learner_at


async def _unit(app) -> uuid.UUID:
    async with app.state.sessionmaker() as session:
        await sync_speaking(session, StubClient("s1", [task("S-A1-PL-01")]), now=app.state.clock())
        version = CurriculumVersion(label="t", status="draft")
        session.add(version)
        await session.flush()
        unit = Unit(
            version_id=version.id,
            level="A1",
            position=1,
            theme="Food & drink",
            title_kk="k",
            title_ru="r",
            can_do_kk="k",
            can_do_ru="r",
        )
        session.add(unit)
        await session.commit()
        return unit.id


async def _add(app, **fields) -> None:
    async with app.state.sessionmaker() as session:
        session.add(Mission(id=uuid.uuid4(), position=fields.pop("position", 1), **fields))
        await session.commit()


async def test_listening_mission_needs_a_listening_item(app):
    unit_id = await _unit(app)
    await seed_items(app, "listening", [listening_row()])
    await seed_items(app, "reading", [reading_row("R-A1-01", level="A1")])
    with pytest.raises(IntegrityError):
        await _add(app, unit_id=unit_id, kind=LISTENING, tilmate_task_id="S-A1-PL-01")
    with pytest.raises(IntegrityError):
        await _add(app, unit_id=unit_id, kind=LISTENING, library_source="reading", library_id="R-A1-01")
    await _add(app, unit_id=unit_id, kind=LISTENING, library_source="listening", library_id="L-A1-01")
    await _add(app, unit_id=unit_id, kind=READING, library_source="reading", library_id="R-A1-01", position=2)


async def test_task_mission_needs_a_task(app):
    unit_id = await _unit(app)
    await seed_items(app, "listening", [listening_row()])
    with pytest.raises(IntegrityError):
        await _add(app, unit_id=unit_id, kind="task")
    with pytest.raises(IntegrityError):
        await _add(
            app,
            unit_id=unit_id,
            kind="task",
            tilmate_task_id="S-A1-PL-01",
            library_source="listening",
            library_id="L-A1-01",
        )
    await _add(app, unit_id=unit_id, kind="checkpoint", tilmate_task_id="S-A1-PL-01")


async def test_library_item_must_exist(app):
    unit_id = await _unit(app)
    with pytest.raises(IntegrityError):
        await _add(app, unit_id=unit_id, kind=LISTENING, library_source="listening", library_id="L-NOPE")


async def test_comprehension_run_round_trip(app, client, sender):
    user_id, _ = await learner_at(app, client, sender)
    now = app.state.clock()
    async with app.state.sessionmaker() as session:
        session.add(
            ComprehensionRun(
                user_id=user_id,
                source="listening",
                item_id="L-A1-01",
                answers={"1": "on the bus"},
                correct=1,
                total=3,
                item_hash="h",
                finished_at=now,
            )
        )
        await session.commit()
        run = (await session.scalars(ComprehensionRun.__table__.select())).first()
    assert run is not None
