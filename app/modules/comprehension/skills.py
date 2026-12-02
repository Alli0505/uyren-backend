"""Listening and reading progress for Прогресс (docs/listening-reading-v1.md)."""

import uuid
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.comprehension.models import ComprehensionRun

RECENT_RUNS = 5


async def comprehension_skill(session: AsyncSession, user_id: uuid.UUID, source: str) -> dict[str, Any]:
    """`done`: distinct clips or texts finished; `recent_score`: share of right answers over the last five
    runs (repeats included), null before any."""
    mine = (ComprehensionRun.user_id == user_id, ComprehensionRun.source == source)
    done = await session.scalar(select(func.count(func.distinct(ComprehensionRun.item_id))).where(*mine))
    recent = (
        await session.execute(
            select(ComprehensionRun.correct, ComprehensionRun.total)
            .where(*mine)
            .order_by(ComprehensionRun.finished_at.desc(), ComprehensionRun.id)
            .limit(RECENT_RUNS)
        )
    ).all()
    total = sum(t for _, t in recent)
    score = round(sum(c for c, _ in recent) / total, 2) if total else None
    return {"done": int(done or 0), "recent_score": score}
