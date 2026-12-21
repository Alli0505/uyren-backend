"""Aged learner content for the retention tests: everything is made at the app clock's time."""

import os
import uuid
from datetime import datetime
from pathlib import Path

from sqlalchemy import select

from app.modules.assessment.models import Assessment, Mistake
from app.modules.assessment.pipeline import assess_run, queue_assessment
from app.modules.assessment.stub import StubGrader
from app.modules.beta.models import Feedback
from app.modules.comprehension.models import ComprehensionRun
from app.modules.mission.runs import MissionRun, MissionTurn
from tests.assessment.helpers import GOOD, finished_run


def run_dir(app, run_id: uuid.UUID) -> Path:
    return Path(app.state.settings.audio_dir) / "runs" / str(run_id)


def age_files(folder: Path, when: datetime) -> None:
    """The files as if saved at `when` (the test clock never moves the file system's)."""
    for path in [*folder.rglob("*"), folder]:
        os.utime(path, (when.timestamp(), when.timestamp()))


async def graded_run(app, user_id: uuid.UUID) -> uuid.UUID:
    """A finished, graded run with audio and one saved mistake."""
    now = app.state.clock()
    run_id = await finished_run(app, user_id, GOOD)
    age_files(run_dir(app, run_id), now)
    async with app.state.sessionmaker() as session:
        await queue_assessment(session, run_id, now=now)
        await assess_run(session, run_id, StubGrader(), None, app.state.audio_store, now=now)
        session.add(
            Mistake(
                user_id=user_id,
                run_id=run_id,
                turn_index=1,
                original="I want plov",
                better="I would like plov",
                created_at=now,
                next_review_at=now,
            )
        )
        await session.commit()
    return run_id


async def answered_clip(app, user_id: uuid.UUID) -> uuid.UUID:
    async with app.state.sessionmaker() as session:
        run = ComprehensionRun(
            user_id=user_id,
            source="listening",
            item_id="L-A1-01",
            answers={"1": "b", "2": "nineteen"},
            correct=1,
            total=2,
            item_hash="h",
            finished_at=app.state.clock(),
        )
        session.add(run)
        await session.commit()
        return run.id


async def sent_feedback(app, user_id: uuid.UUID) -> uuid.UUID:
    async with app.state.sessionmaker() as session:
        row = Feedback(
            user_id=user_id,
            text="My name is Asel and I like it",
            rating=5,
            screen="today",
            app_version="1.0.0",
            platform="ios",
            created_at=app.state.clock(),
        )
        session.add(row)
        await session.commit()
        return row.id


async def turns_of(app, run_id: uuid.UUID) -> list[MissionTurn]:
    async with app.state.sessionmaker() as session:
        query = select(MissionTurn).where(MissionTurn.run_id == run_id).order_by(MissionTurn.index)
        return list((await session.scalars(query)).all())


async def report_of(app, run_id: uuid.UUID) -> dict:
    async with app.state.sessionmaker() as session:
        return await session.scalar(select(Assessment.report).where(Assessment.run_id == run_id))


async def mistakes_of(app, run_id: uuid.UUID) -> list[Mistake]:
    async with app.state.sessionmaker() as session:
        return list((await session.scalars(select(Mistake).where(Mistake.run_id == run_id))).all())


async def get_row(app, model, row_id: uuid.UUID):
    async with app.state.sessionmaker() as session:
        return await session.get(model, row_id)


async def run_row(app, run_id: uuid.UUID) -> MissionRun:
    return await get_row(app, MissionRun, run_id)
