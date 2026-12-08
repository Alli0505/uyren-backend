"""Moving up a level by finishing the path (docs/placement-v1.md, "How a level changes").

Checked when the learner's level, path or progress is read, not when a mission ends: a mission ends in four
different places (a call, a recorded answer, a posted clip or text, a graded text), and a learner who finished
a level before this rule existed is moved up the same way.
"""

import uuid
from datetime import datetime
from typing import Any, cast

from sqlalchemy import CursorResult, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.curriculum.service import path_for
from app.modules.mission.runs import AccountClosed, lock_live_learner
from app.modules.placement.models import LEVELS, PATH_COMPLETED, LearnerLevel
from app.modules.placement.service import stored_level


def path_completed(path: dict[str, Any]) -> bool:
    """Every mission the path shows is done, and there is at least one. The path must have been built with
    writing missions (`path_for(…, writing=True)`): they count like the others."""
    missions = [m for unit in path["units"] for m in unit["missions"]]
    return bool(missions) and all(m["state"] == "done" for m in missions)


async def _move(session: AsyncSession, user_id: uuid.UUID, current: str, target: str, now: datetime) -> bool:
    """Only from `current`: two reads at once, or a level check finishing meanwhile, never move it twice."""
    try:
        await lock_live_learner(session, user_id)
    except AccountClosed:
        await session.rollback()
        return False
    result = await session.execute(
        update(LearnerLevel)
        .where(LearnerLevel.user_id == user_id, LearnerLevel.level == current)
        .values(level=target, source=PATH_COMPLETED, placement_run_id=None, updated_at=now)
    )
    await session.commit()
    return cast(CursorResult[Any], result).rowcount == 1


async def level_up_if_complete(
    session: AsyncSession, user_id: uuid.UUID, now: datetime, known_path: dict[str, Any] | None = None
) -> str | None:
    """Moves the learner to the next level while every mission of their level's path is done; returns their
    level afterwards (None when they have none: only onboarding or the level check gives the first one).

    `known_path`: a path already built for this learner with writing missions, used instead of building it
    again when it is the one for their level."""
    level = await stored_level(session, user_id)
    while level in LEVELS[:-1]:
        known = known_path is not None and known_path["level"] == level
        path = known_path if known else await path_for(session, user_id, level, writing=True)
        if not path_completed(cast(dict[str, Any], path)):
            break
        target = LEVELS[LEVELS.index(level) + 1]
        if not await _move(session, user_id, level, target, now):
            return await stored_level(session, user_id)
        level = target
    return level
