"""Reading and setting the learner's level, and scoring a finished placement call."""

import logging
import uuid
from dataclasses import asdict
from datetime import datetime
from typing import Any, cast

from sqlalchemy import CursorResult, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.modules.billing.quota import placement_allowed
from app.modules.curriculum.access import is_vip
from app.modules.mission.runs import (
    AccountClosed,
    MissionRun,
    MissionTurn,
    lock_live_learner,
    lock_live_run_owner,
)
from app.modules.placement.models import CHOSEN, PLACEMENT, LearnerLevel
from app.modules.placement.score import Answer, Placement, placed_level
from app.modules.placement.script import PLACEMENT_TASK_ID

logger = logging.getLogger("uyren.placement")
ENGLISH_SHARE = 0.5


async def level_view(session: AsyncSession, user_id: uuid.UUID, now: datetime) -> dict[str, Any]:
    row = await session.get(LearnerLevel, user_id)
    return {
        "level": row.level if row else None,
        "source": row.source if row else None,
        "updated_at": row.updated_at.isoformat() if row else None,
        "placement_available": await placement_allowed(session, user_id, now),
        # Choosing by hand is for onboarding only: once there is a level, `PUT /v1/level` is refused, except
        # for VIP, who may choose any level at any time.
        "can_choose": row is None or await is_vip(session, user_id),
    }


async def learner_level_view(session: AsyncSession, user_id: uuid.UUID) -> dict[str, Any]:
    """The stored level as the path and progress responses carry it (`learner_level`)."""
    row = await session.get(LearnerLevel, user_id)
    return {
        "level": row.level if row else None,
        "source": row.source if row else None,
        "updated_at": row.updated_at.isoformat() if row else None,
    }


async def choose_first_level(session: AsyncSession, user_id: uuid.UUID, level: str, now: datetime) -> bool:
    """The learner's own choice in onboarding. False, changing nothing, when they already have a different
    level (sending the same choice again is fine), unless they are VIP: a VIP learner's choice always replaces
    their level. Raises AccountClosed for a deleted learner."""
    if await is_vip(session, user_id):
        await set_level(session, user_id, level, CHOSEN, now)
        return True
    await lock_live_learner(session, user_id)
    result = await session.execute(
        insert(LearnerLevel)
        .values(user_id=user_id, level=level, source=CHOSEN, placement_run_id=None, updated_at=now)
        .on_conflict_do_nothing(index_elements=[LearnerLevel.user_id])
    )
    created = cast(CursorResult[Any], result).rowcount == 1
    kept = created or await session.scalar(select(LearnerLevel.level).where(LearnerLevel.user_id == user_id))
    await session.commit()
    return created or kept == level


async def stored_level(session: AsyncSession, user_id: uuid.UUID) -> str | None:
    """The learner's level, or None when it was never set."""
    return await session.scalar(select(LearnerLevel.level).where(LearnerLevel.user_id == user_id))


async def set_level(
    session: AsyncSession,
    user_id: uuid.UUID,
    level: str,
    source: str,
    now: datetime,
    run_id: uuid.UUID | None = None,
) -> None:
    """Raises AccountClosed, writing nothing, once the learner has deleted their account."""
    await lock_live_learner(session, user_id)
    values = {"level": level, "source": source, "placement_run_id": run_id, "updated_at": now}
    await session.execute(
        insert(LearnerLevel)
        .values(user_id=user_id, **values)
        .on_conflict_do_update(index_elements=[LearnerLevel.user_id], set_=values)
    )
    await session.commit()


async def _placement_of(session: AsyncSession, run_id: uuid.UUID) -> Placement:
    turns = (
        await session.scalars(
            select(MissionTurn).where(MissionTurn.run_id == run_id).order_by(MissionTurn.index)
        )
    ).all()
    answers = [
        Answer(t.point_id, t.text, (t.languages or {}).get("en", 0.0) >= ENGLISH_SHARE, t.rescue)
        for t in turns
    ]
    return placed_level(answers)


async def finish_placement(session: AsyncSession, run_id: uuid.UUID, now: datetime) -> None:
    """Sets the level from a finished placement run. Nothing is written for a deleted learner."""
    try:
        await lock_live_run_owner(session, run_id)
    except AccountClosed:
        await session.rollback()
        return
    run = await session.get(MissionRun, run_id)
    if run is None or run.finished_at is None or run.tilmate_task_id != PLACEMENT_TASK_ID:
        await session.rollback()
        return
    current = await session.get(LearnerLevel, run.user_id)
    if current is not None and (current.placement_run_id == run_id or current.updated_at > run.finished_at):
        await session.rollback()  # already set by this call, or a newer level was chosen since
        return
    placement = await _placement_of(session, run_id)
    await set_level(session, run.user_id, placement.level, PLACEMENT, now, run_id)
    logger.info("Placement run %s placed the learner at %s", run_id, placement.level)


async def placement_result(session: AsyncSession, user_id: uuid.UUID, run_id: uuid.UUID) -> dict[str, Any]:
    run = await session.get(MissionRun, run_id)
    if (
        run is None
        or run.user_id != user_id
        or run.tilmate_task_id != PLACEMENT_TASK_ID
        or run.finished_at is None
        # The steps are worked out from the transcript: without it they would show the lowest level.
        or run.content_erased_at is not None
    ):
        raise AppError("not_found", "No such placement", 404)
    placement = await _placement_of(session, run_id)
    return {
        "level": placement.level,
        "provisional": placement.provisional,
        "steps": [asdict(step) for step in placement.steps],
    }
