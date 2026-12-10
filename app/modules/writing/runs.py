"""A learner's writing progress per task, for the path (docs/writing-v1.md)."""

import uuid
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import distinct_on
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


async def first_graded_at(session: AsyncSession, user_id: uuid.UUID) -> dict[str, datetime]:
    """Writing task id → when the learner's first text on it was graded."""
    rows = await session.execute(
        select(
            WritingAttempt.task_id,
            func.min(func.coalesce(WritingAttempt.graded_at, WritingAttempt.created_at)),
        )
        .where(WritingAttempt.user_id == user_id, WritingAttempt.status == GRADED)
        .group_by(WritingAttempt.task_id)
    )
    return {task_id: when for task_id, when in rows.all()}


async def latest_graded_attempt_ids(session: AsyncSession, user_id: uuid.UUID) -> dict[str, uuid.UUID]:
    """Writing task id → the learner's newest graded text (`GET /v1/writing/attempts/{id}` has its report)."""
    rows = await session.execute(
        select(WritingAttempt.task_id, WritingAttempt.id)
        .where(WritingAttempt.user_id == user_id, WritingAttempt.status == GRADED)
        .ext(distinct_on(WritingAttempt.task_id))
        .order_by(WritingAttempt.task_id, WritingAttempt.created_at.desc(), WritingAttempt.id)
    )
    return {task_id: attempt_id for task_id, attempt_id in rows.all()}
