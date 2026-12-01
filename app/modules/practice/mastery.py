"""Topic mastery (docs/practice-v1.md): at least 8 of the last 10 marked answers right, over at least 2 Almaty
days. A later speaking correction on a mastered topic sets it back and restarts its count."""

import uuid
from datetime import date, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.practice.models import TopicProgress

MASTERY_WINDOW = 10
MASTERY_RIGHT = 8
MASTERY_DAYS = 2
NEW = "new"
PRACTISING = "practising"
MASTERED = "mastered"


def _is_mastered(recent: list[dict]) -> bool:
    right = sum(1 for r in recent if r.get("ok"))
    days = {r.get("day") for r in recent}
    return len(recent) >= MASTERY_WINDOW and right >= MASTERY_RIGHT and len(days) >= MASTERY_DAYS


def apply_results(
    row: TopicProgress | None,
    user_id: uuid.UUID,
    topic_id: str,
    results: list[bool],
    day: date,
    now: datetime,
) -> TopicProgress:
    if row is None:
        row = TopicProgress(user_id=user_id, topic_id=topic_id, state=PRACTISING, recent=[], updated_at=now)
    recent = [*(row.recent or []), *({"ok": ok, "day": day.isoformat()} for ok in results)]
    row.recent = recent[-MASTERY_WINDOW:]
    if _is_mastered(row.recent):
        if row.state != MASTERED:
            row.mastered_at = now
        row.state = MASTERED
    else:
        row.state = PRACTISING
        row.mastered_at = None
    row.updated_at = now
    return row


async def knock_back(session: AsyncSession, user_id: uuid.UUID, topic_ids: set[str], now: datetime) -> None:
    """A speaking report corrected these topics: mastered ones start over."""
    if not topic_ids:
        return
    rows = await session.scalars(
        select(TopicProgress).where(
            TopicProgress.user_id == user_id,
            TopicProgress.topic_id.in_(topic_ids),
            TopicProgress.state == MASTERED,
        )
    )
    for row in rows.all():
        row.state = PRACTISING
        row.recent = []
        row.mastered_at = None
        row.updated_at = now
