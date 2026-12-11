"""Exercise sets on one grammar topic, picked from the library copy (docs/practice-v1.md)."""

import random
import uuid
from collections import defaultdict
from datetime import date, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.modules.assessment.models import Mistake
from app.modules.library.models import LibraryItem
from app.modules.library.repository import LEVEL_ORDER
from app.modules.placement.service import stored_level
from app.modules.practice.exercises import exercise_view
from app.modules.practice.mastery import PRACTISING
from app.modules.practice.models import PracticeAttempt, PracticeSet, TopicProgress
from app.modules.progress.days import local_day

TOPIC_SET_SIZE = 10
WARMUP_SET_SIZE = 3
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


async def _last_answered(session: AsyncSession, user_id: uuid.UUID, topic_id: str) -> dict[str, datetime]:
    """When the learner last answered each item of the topic, ever."""
    rows = await session.execute(
        select(PracticeAttempt.item_id, func.max(PracticeAttempt.at))
        .where(PracticeAttempt.user_id == user_id, PracticeAttempt.topic_id == topic_id)
        .group_by(PracticeAttempt.item_id)
    )
    return {item_id: at for item_id, at in rows.all()}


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
    # Sets walk through the whole topic: items never answered first (easy to hard), and only once every
    # item has been seen do the longest-unseen come back.
    last = await _last_answered(session, user_id, topic_id)
    picked = _pick([i for i in offered if i.id not in last], size)
    if len(picked) < size:
        seen = sorted(
            (i for i in offered if i.id in last),
            key=lambda i: (last[i.id], random.random()),  # noqa: S311  (variety only)
        )
        picked += seen[: size - len(picked)]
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
        user_id=user_id,
        kind=kind,
        topic_id=topic_id,
        item_ids=[i.id for i in items],
        item_hashes=[i.payload_hash for i in items],
        day=day,
        created_at=now,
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
        "items": [exercise_view(i.id, i.payload, seed=str(practice_set.id)) for i in items],
    }


def _share_right(row: TopicProgress) -> float:
    recent = row.recent or []
    return sum(1 for r in recent if r.get("ok")) / len(recent) if recent else 0.0


def _allowed_levels(level: str) -> list[str]:
    return list(LEVEL_ORDER[: LEVEL_ORDER.index(level) + 1]) if level in LEVEL_ORDER else [DEFAULT_LEVEL]


async def weakest_topic(session: AsyncSession, user_id: uuid.UUID, level: str) -> str | None:
    """The weakest `practising` topic at or below the level; else the newest fix's topic."""
    levels = _allowed_levels(level)
    rows = (
        await session.execute(
            select(TopicProgress)
            .join(
                LibraryItem,
                (LibraryItem.source == "grammar_topics") & (LibraryItem.id == TopicProgress.topic_id),
            )
            .where(
                TopicProgress.user_id == user_id,
                TopicProgress.state == PRACTISING,
                LibraryItem.retired_at.is_(None),
                LibraryItem.level.in_(levels),
            )
        )
    ).scalars()
    practising = sorted(rows.all(), key=lambda r: (_share_right(r), r.updated_at))
    if practising:
        return practising[0].topic_id
    return await session.scalar(
        select(Mistake.topic_id)
        .join(LibraryItem, (LibraryItem.source == "grammar_topics") & (LibraryItem.id == Mistake.topic_id))
        .where(
            Mistake.user_id == user_id,
            Mistake.topic_id.is_not(None),
            LibraryItem.retired_at.is_(None),
            LibraryItem.level.in_(_allowed_levels(_one_up(level))),
        )
        .order_by(Mistake.created_at.desc(), Mistake.id)
        .limit(1)
    )


def _one_up(level: str) -> str:
    if level not in LEVEL_ORDER:
        return DEFAULT_LEVEL
    return LEVEL_ORDER[min(LEVEL_ORDER.index(level) + 1, len(LEVEL_ORDER) - 1)]


async def _items_by_id(session: AsyncSession, ids: list[str]) -> list[LibraryItem]:
    rows = await session.scalars(
        select(LibraryItem).where(
            LibraryItem.source == "grammar_items", LibraryItem.id.in_(ids), LibraryItem.retired_at.is_(None)
        )
    )
    found = {item.id: item for item in rows.all()}
    return [found[i] for i in ids if i in found]


async def todays_warmup_set(
    session: AsyncSession, user_id: uuid.UUID, now: datetime
) -> dict[str, Any] | None:
    """Today's mini-set (Almaty day): the same one until its results are posted, then none until tomorrow."""
    today = local_day(now)
    existing = await session.scalar(
        select(PracticeSet).where(
            PracticeSet.user_id == user_id, PracticeSet.kind == "warmup", PracticeSet.day == today
        )
    )
    if existing is not None:
        if existing.posted_at is not None:
            return None
        topic = await session.get(LibraryItem, ("grammar_topics", existing.topic_id))
        items = await _items_by_id(session, existing.item_ids)
        return set_view(existing, topic, items) if topic is not None and items else None
    level = await learner_level(session, user_id)
    topic_id = await weakest_topic(session, user_id, level)
    if topic_id is None:
        return None
    topic = await session.get(LibraryItem, ("grammar_topics", topic_id))
    if topic is None:
        return None
    try:
        async with session.begin_nested():  # two warm-ups at once: the unique day index keeps one
            practice_set, items = await new_set(
                session, user_id, topic_id, WARMUP_SET_SIZE, "warmup", now, today
            )
    except AppError:
        return None  # the topic has no exercises
    except IntegrityError:
        return await todays_warmup_set(session, user_id, now)
    return set_view(practice_set, topic, items)
