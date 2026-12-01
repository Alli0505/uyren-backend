"""Exercise sets on one grammar topic, picked from the library copy (docs/practice-v1.md)."""

import random
import uuid
from collections import defaultdict
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.modules.library.models import LibraryItem
from app.modules.library.repository import LEVEL_ORDER
from app.modules.placement.service import stored_level
from app.modules.practice.exercises import exercise_view
from app.modules.practice.models import PracticeAttempt, PracticeSet

TOPIC_SET_SIZE = 5
WARMUP_SET_SIZE = 3
RECENT_DAYS = 14
MAX_PER_FORMAT = 2
DEFAULT_LEVEL = "A1"


async def learner_level(session: AsyncSession, user_id: uuid.UUID) -> str:
    level = await stored_level(session, user_id)
    return level if level in LEVEL_ORDER else DEFAULT_LEVEL


def _reachable(topic_level: str, level: str) -> bool:
    """A topic at most one level above the learner's (the grader may name one)."""
    if topic_level not in LEVEL_ORDER:
        return False
    return LEVEL_ORDER.index(topic_level) <= LEVEL_ORDER.index(level) + 1


async def topic_or_404(session: AsyncSession, topic_id: str, level: str) -> LibraryItem:
    topic = await session.get(LibraryItem, ("grammar_topics", topic_id))
    if topic is None or topic.retired_at is not None or not _reachable(topic.level or "", level):
        raise AppError("topic_not_found", "No such grammar topic", 404)
    return topic


async def _offered(session: AsyncSession, topic_id: str) -> list[LibraryItem]:
    rows = await session.scalars(
        select(LibraryItem).where(
            LibraryItem.source == "grammar_items",
            LibraryItem.topic == topic_id,
            LibraryItem.retired_at.is_(None),
        )
    )
    return [item for item in rows.all() if item.payload.get("offered") is not False]


async def _recent_ids(session: AsyncSession, user_id: uuid.UUID, topic_id: str, now: datetime) -> set[str]:
    rows = await session.scalars(
        select(PracticeAttempt.item_id).where(
            PracticeAttempt.user_id == user_id,
            PracticeAttempt.topic_id == topic_id,
            PracticeAttempt.at >= now - timedelta(days=RECENT_DAYS),
        )
    )
    return set(rows.all())


def _difficulty(item: LibraryItem) -> int:
    value = item.payload.get("difficulty")
    return value if isinstance(value, int) else 0


def _pick(pool: list[LibraryItem], size: int) -> list[LibraryItem]:
    """Easiest first within each format, at most two of a format while others remain, then easy-to-hard."""
    by_format: dict[str, list[LibraryItem]] = defaultdict(list)
    for item in sorted(pool, key=lambda i: (_difficulty(i), random.random())):  # noqa: S311  (variety only)
        by_format[str(item.payload.get("format"))].append(item)
    # Formats with options first: they are the quickest to answer on a phone.
    order = sorted(by_format, key=lambda f: (by_format[f][0].payload.get("answer_mode") != "choice", f))
    chosen: list[LibraryItem] = []
    for cap in (MAX_PER_FORMAT, size):
        for fmt in order:
            for item in by_format[fmt][:cap]:
                if len(chosen) < size and item not in chosen:
                    chosen.append(item)
    return sorted(chosen, key=_difficulty)


async def choose_items(
    session: AsyncSession, user_id: uuid.UUID, topic_id: str, size: int, now: datetime
) -> list[LibraryItem]:
    offered = await _offered(session, topic_id)
    if not offered:
        raise AppError("no_items", "This topic has no exercises yet", 404)
    recent = await _recent_ids(session, user_id, topic_id, now)
    fresh = [i for i in offered if i.id not in recent]
    picked = _pick(fresh, size)
    if len(picked) < size:  # a small topic, or one practised a lot lately
        picked += _pick([i for i in offered if i.id in recent], size - len(picked))
    return sorted(picked, key=_difficulty)


async def new_set(
    session: AsyncSession,
    user_id: uuid.UUID,
    topic_id: str,
    size: int,
    kind: str,
    now: datetime,
    day: date | None = None,
) -> tuple[PracticeSet, list[LibraryItem]]:
    items = await choose_items(session, user_id, topic_id, size, now)
    practice_set = PracticeSet(
        user_id=user_id, kind=kind, topic_id=topic_id, item_ids=[i.id for i in items], day=day, created_at=now
    )
    session.add(practice_set)
    await session.flush()
    return practice_set, items


def set_view(practice_set: PracticeSet, topic: LibraryItem, items: list[LibraryItem]) -> dict[str, Any]:
    payload = topic.payload
    return {
        "set_id": str(practice_set.id),
        "topic": {
            "id": topic.id,
            "level": topic.level,
            "name_kk": payload.get("topic_name_kk") or "",
            "name_ru": payload.get("topic_name_ru") or "",
        },
        "items": [exercise_view(i.id, i.payload) for i in items],
    }
