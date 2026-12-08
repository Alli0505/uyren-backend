"""The learner's latest graded answer per speaking task, for the path (docs/curriculum-v1.md)."""

import uuid

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.assessment.models import DONE, Assessment
from app.modules.mission.runs import MissionRun


async def latest_graded_run_ids(session: AsyncSession, user_id: uuid.UUID) -> dict[str, uuid.UUID]:
    """Tilmate task id → the newest finished run with a `done` report. One query for the whole path."""
    rows = await session.execute(
        select(MissionRun.tilmate_task_id, MissionRun.id)
        .join(Assessment, Assessment.run_id == MissionRun.id)
        .where(MissionRun.user_id == user_id, MissionRun.finished_at.is_not(None), Assessment.status == DONE)
        .ext(distinct_on(MissionRun.tilmate_task_id))
        .order_by(MissionRun.tilmate_task_id, MissionRun.finished_at.desc(), MissionRun.id.desc())
    )
    return {task_id: run_id for task_id, run_id in rows.all()}
