"""Which clips and texts a learner has finished."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.comprehension.models import ComprehensionRun


async def finished_item_ids(session: AsyncSession, user_id: uuid.UUID) -> set[tuple[str, str]]:
    """(source, item id) of every clip and text the learner answered in full. Keyed by item, like speaking
    progress is keyed by task, so it survives new curriculum versions."""
    rows = await session.execute(
        select(ComprehensionRun.source, ComprehensionRun.item_id)
        .where(ComprehensionRun.user_id == user_id)
        .distinct()
    )
    return {(source, item_id) for source, item_id in rows.all()}


async def first_answered_at(session: AsyncSession, user_id: uuid.UUID) -> dict[tuple[str, str], datetime]:
    """(source, item id) → when the learner first answered it in full."""
    rows = await session.execute(
        select(ComprehensionRun.source, ComprehensionRun.item_id, func.min(ComprehensionRun.finished_at))
        .where(ComprehensionRun.user_id == user_id)
        .group_by(ComprehensionRun.source, ComprehensionRun.item_id)
    )
    return {(source, item_id): when for source, item_id, when in rows.all()}


async def latest_runs(session: AsyncSession, user_id: uuid.UUID) -> dict[tuple[str, str], ComprehensionRun]:
    """(source, item id) → the learner's newest run on that clip or text. One query for the whole path."""
    rows = await session.scalars(
        select(ComprehensionRun)
        .where(ComprehensionRun.user_id == user_id)
        .ext(distinct_on(ComprehensionRun.source, ComprehensionRun.item_id))
        .order_by(
            ComprehensionRun.source,
            ComprehensionRun.item_id,
            ComprehensionRun.finished_at.desc(),
            ComprehensionRun.id.desc(),
        )
    )
    return {(run.source, run.item_id): run for run in rows.all()}


def result_view(run: ComprehensionRun, item_hash: str) -> dict[str, Any]:
    """What the app needs to show a finished clip or text again. `answers` is `{"<q_no>": "<answer>"}` as
    posted (null if none were kept); `item_changed` says the questions were edited since, so the answers may
    no longer line up with them."""
    return {
        "run_id": str(run.id),
        "correct": run.correct,
        "total": run.total,
        "answers": run.answers or None,
        "finished_at": run.finished_at.isoformat(),
        "item_changed": run.item_hash != item_hash,
    }
