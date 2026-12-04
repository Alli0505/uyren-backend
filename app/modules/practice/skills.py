"""Grammar and vocabulary progress for Прогресс, and the topic list to practise from (docs/practice-v1.md).

The grammar headline counts the learner's current level only: a reachable goal per level; lower-level
topics are never assumed known (owner, 1 Dec 2026)."""

import uuid
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.assessment.skills import speaking_skill
from app.modules.comprehension.skills import comprehension_skill
from app.modules.library.models import LibraryItem
from app.modules.library.repository import LEVEL_ORDER
from app.modules.practice.mastery import MASTERED, NEW, PRACTISING
from app.modules.practice.models import LearnerWord, TopicProgress
from app.modules.writing.skills import writing_skill


async def _topics(session: AsyncSession, levels: list[str]) -> list[LibraryItem]:
    rows = await session.scalars(
        select(LibraryItem)
        .where(
            LibraryItem.source == "grammar_topics",
            LibraryItem.retired_at.is_(None),
            LibraryItem.level.in_(levels),
        )
        .order_by(LibraryItem.payload["topic_ord"].as_integer(), LibraryItem.id)
    )
    return list(rows.all())


async def _progress(session: AsyncSession, user_id: uuid.UUID) -> dict[str, TopicProgress]:
    rows = await session.scalars(select(TopicProgress).where(TopicProgress.user_id == user_id))
    return {row.topic_id: row for row in rows.all()}


def _below(level: str) -> list[str]:
    return list(LEVEL_ORDER[: LEVEL_ORDER.index(level)]) if level in LEVEL_ORDER else []


async def grammar_skill(session: AsyncSession, user_id: uuid.UUID, level: str) -> dict[str, Any]:
    progress = await _progress(session, user_id)
    mastered = {tid for tid, row in progress.items() if row.state == MASTERED}
    current = await _topics(session, [level])
    earlier = await _topics(session, _below(level))
    return {
        "level": level,
        "mastered": sum(1 for t in current if t.id in mastered),
        "total": len(current),
        "earlier_mastered": sum(1 for t in earlier if t.id in mastered),
    }


async def vocabulary_skill(session: AsyncSession, user_id: uuid.UUID) -> dict[str, int]:
    row = (
        await session.execute(
            select(func.count(), func.count(LearnerWord.used_at), func.count(LearnerWord.known_at)).where(
                LearnerWord.user_id == user_id
            )
        )
    ).one()
    return {"seen": row[0], "used": row[1], "known": row[2]}


async def skills(session: AsyncSession, user_id: uuid.UUID, level: str) -> dict[str, Any]:
    return {
        "grammar": await grammar_skill(session, user_id, level),
        "vocabulary": await vocabulary_skill(session, user_id),
        "speaking": await speaking_skill(session, user_id),
        "listening": await comprehension_skill(session, user_id, "listening"),
        "reading": await comprehension_skill(session, user_id, "reading"),
        "writing": await writing_skill(session, user_id),
    }


def _share_right(row: TopicProgress | None) -> float:
    recent = row.recent if row else []
    return sum(1 for r in recent if r.get("ok")) / len(recent) if recent else 0.0


async def topic_list(session: AsyncSession, user_id: uuid.UUID, level: str) -> dict[str, Any]:
    """Current level first, then lower levels (nearest first). Within a level: practising (weakest first),
    new (tilmate order), mastered."""
    progress = await _progress(session, user_id)
    rank = {PRACTISING: 0, NEW: 1, MASTERED: 2}
    out: list[dict[str, Any]] = []
    for lvl in [level, *reversed(_below(level))]:
        rows = []
        for order, topic in enumerate(await _topics(session, [lvl])):
            row = progress.get(topic.id)
            state = row.state if row else NEW
            weak = _share_right(row) if state == PRACTISING else 0.0
            rows.append((rank.get(state, 1), weak, order, topic, state))
        for _, _, _, topic, state in sorted(rows, key=lambda r: r[:3]):
            p = topic.payload
            out.append(
                {
                    "id": topic.id,
                    "level": topic.level,
                    "category": p.get("category") or "",
                    "name_kk": p.get("topic_name_kk") or "",
                    "name_ru": p.get("topic_name_ru") or "",
                    "state": state,
                }
            )
    return {"level": level, "topics": out}
