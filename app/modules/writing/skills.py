"""Writing progress for Прогресс (docs/writing-v1.md)."""

import uuid
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.writing.models import GRADED, WritingAttempt
from app.modules.writing.report import MAX_TOTAL

RECENT_TEXTS = 5


async def writing_skill(session: AsyncSession, user_id: uuid.UUID) -> dict[str, Any]:
    """`done`: distinct tasks with a graded text; `recent_total`: mean total of the last five graded texts
    (out of `max_total`: tilmate's Writing scale, which the speaking change of 8 Dec 2026 left alone), null
    before any."""
    graded = (WritingAttempt.user_id == user_id, WritingAttempt.status == GRADED)
    done = await session.scalar(select(func.count(func.distinct(WritingAttempt.task_id))).where(*graded))
    recent = (
        await session.scalars(
            select(WritingAttempt.total)
            .where(*graded, WritingAttempt.total.is_not(None))
            .order_by(WritingAttempt.graded_at.desc(), WritingAttempt.id)
            .limit(RECENT_TEXTS)
        )
    ).all()
    totals = [t for t in recent if t is not None]
    return {
        "done": int(done or 0),
        "recent_total": round(sum(totals) / len(totals), 2) if totals else None,
        "max_total": float(MAX_TOTAL),
    }
