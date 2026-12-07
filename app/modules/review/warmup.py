"""Warm-up: the learner says due fixes from the mistake bank again; each review moves a fixed step."""

import uuid
from collections.abc import Sequence
from datetime import datetime
from typing import Any

from sqlalchemy import ColumnElement, and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.modules.assessment.models import Mistake
from app.modules.practice.sets import todays_warmup_set
from app.modules.practice.words import due_word_count, due_words
from app.modules.review.spacing import AGAIN_WAIT, LAST_STEP, RIGHT_WAITS, Result

WARMUP_SIZE = 3


def mistake_view(m: Mistake) -> dict[str, Any]:
    return {
        "id": str(m.id),
        "run_id": str(m.run_id),
        "turn": m.turn_index,
        "original": m.original,
        "better": m.better,
        "why_kk": m.why_kk,
        "why_ru": m.why_ru,
        "why_en": m.why_en,
        "topic_id": m.topic_id,
        "next_review_at": m.next_review_at.isoformat(),
        "step": m.review_step,
        "mastered": m.mastered_at is not None,
    }


def _due_now(now: datetime) -> ColumnElement[bool]:
    return and_(Mistake.mastered_at.is_(None), Mistake.next_review_at <= now)


def _due(user_id: uuid.UUID, now: datetime) -> ColumnElement[bool]:
    return and_(Mistake.user_id == user_id, _due_now(now))


async def warmup(session: AsyncSession, user_id: uuid.UUID, now: datetime) -> dict[str, Any]:
    items = (
        await session.scalars(
            select(Mistake)
            .where(_due(user_id, now))
            .order_by(Mistake.next_review_at, Mistake.created_at, Mistake.id)
            .limit(WARMUP_SIZE)
        )
    ).all()
    words = await due_words(session, user_id, now)
    grammar = await todays_warmup_set(session, user_id, now)
    await session.commit()  # a new mini-set is kept, so the same one comes back until it is done
    due = await due_count(session, user_id, now) + await due_word_count(session, user_id, now)
    return {
        "items": [mistake_view(m) for m in items],
        "due": due + (1 if grammar else 0),
        "words": words,
        "grammar": grammar,
    }


async def due_count(session: AsyncSession, user_id: uuid.UUID, now: datetime) -> int:
    """How many fixes the learner's warm-up has waiting now."""
    due = await session.scalar(select(func.count()).select_from(Mistake).where(_due(user_id, now)))
    return due or 0


async def review(
    session: AsyncSession, user_id: uuid.UUID, mistake_id: uuid.UUID, result: Result, now: datetime
) -> dict[str, Any]:
    # Row lock: two taps at once must not both move the fix.
    mistake = await session.scalar(
        select(Mistake).where(Mistake.id == mistake_id, Mistake.user_id == user_id).with_for_update()
    )
    if mistake is None:
        raise AppError("not_found", "No such mistake", 404)
    if mistake.mastered_at is not None or mistake.next_review_at > now:
        raise AppError("not_due", "This fix is not due for review", 409)
    mistake.last_reviewed_at = now
    if result == "again":
        mistake.review_step = 0
        mistake.next_review_at = now + AGAIN_WAIT
    elif mistake.review_step >= LAST_STEP:
        mistake.mastered_at = now
    else:
        mistake.next_review_at = now + RIGHT_WAITS[mistake.review_step]
        mistake.review_step += 1
    await session.commit()
    return mistake_view(mistake)


async def due_counts(
    session: AsyncSession, user_ids: Sequence[uuid.UUID], now: datetime
) -> dict[uuid.UUID, int]:
    """`due_count` for many learners in one query; learners with nothing due are left out."""
    rows = await session.execute(
        select(Mistake.user_id, func.count())
        .where(Mistake.user_id.in_(user_ids), _due_now(now))
        .group_by(Mistake.user_id)
    )
    return {user_id: count for user_id, count in rows}
