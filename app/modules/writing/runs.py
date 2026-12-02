"""A learner's writing progress per task, for the path (docs/writing-v1.md)."""

import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.writing.models import GRADED, WritingAttempt


async def best_totals(session: AsyncSession, user_id: uuid.UUID) -> dict[str, float]:
    """Writing task id → the learner's best graded total; a task in here is done."""
    rows = await session.execute(
        select(WritingAttempt.task_id, func.max(WritingAttempt.total))
        .where(WritingAttempt.user_id == user_id, WritingAttempt.status == GRADED)
        .group_by(WritingAttempt.task_id)
    )
    return {task_id: float(total or 0) for task_id, total in rows.all()}
