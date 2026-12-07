"""Posted answers for a set: marked again on the server, stored once, folded into topic mastery."""

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.modules.library.models import LibraryItem
from app.modules.practice.exercises import DEFAULT_LANG, Lang, is_correct
from app.modules.practice.mastery import NEW, apply_results
from app.modules.practice.models import PracticeAttempt, PracticeSet, TopicProgress
from app.modules.progress.days import local_day

MAX_ANSWER_LENGTH = 500


class Answer(BaseModel):
    item_id: str = Field(max_length=48)
    lang: Lang = DEFAULT_LANG  # the variant the learner answered: en | kk | ru
    answer: str = Field(max_length=MAX_ANSWER_LENGTH)


async def _items(session: AsyncSession, ids: list[str]) -> dict[str, LibraryItem]:
    rows = await session.scalars(
        select(LibraryItem).where(
            LibraryItem.source == "grammar_items", LibraryItem.id.in_(ids), LibraryItem.retired_at.is_(None)
        )
    )
    return {item.id: item for item in rows.all()}


async def post_results(
    session: AsyncSession, user_id: uuid.UUID, set_id: uuid.UUID, answers: list[Answer], now: datetime
) -> dict[str, Any]:
    # Row lock: a resend or a double tap waits, then gets the stored summary.
    practice_set = await session.scalar(
        select(PracticeSet).where(PracticeSet.id == set_id, PracticeSet.user_id == user_id).with_for_update()
    )
    if practice_set is None:
        raise AppError("set_not_found", "No such practice set", 404)
    if practice_set.posted_at is not None and practice_set.summary is not None:
        await session.commit()
        return practice_set.summary
    in_set = set(practice_set.item_ids)
    served = dict(zip(practice_set.item_ids, practice_set.item_hashes or [], strict=False))
    given = {a.item_id: a for a in answers if a.item_id in in_set}
    items = await _items(session, list(given))
    results: list[bool] = []
    for item_id, answer in given.items():
        item = items.get(item_id)
        if item is None or served.get(item_id, item.payload_hash) != item.payload_hash:
            continue  # retired, or changed by the sync since the set was served: not this learner's slip
        correct = is_correct(item.payload, answer.lang, answer.answer)
        results.append(correct)
        session.add(
            PracticeAttempt(
                set_id=set_id,
                user_id=user_id,
                item_id=item_id,
                topic_id=practice_set.topic_id,
                correct=correct,
                at=now,
            )
        )
    row = await session.get(TopicProgress, (user_id, practice_set.topic_id), with_for_update=True)
    if results:  # nothing markable leaves the topic as it was (no fake "practising" row)
        row = apply_results(row, user_id, practice_set.topic_id, results, local_day(now), now)
        session.add(row)
    summary = {
        "correct": sum(results),
        "total": len(results),
        "topic": {"id": practice_set.topic_id, "state": row.state if row else NEW},
    }
    practice_set.posted_at = now
    practice_set.summary = summary
    await session.commit()
    return summary
