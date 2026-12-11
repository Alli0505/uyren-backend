"""What a learner may start (docs/daily-sets-v1.md, "Limits: one set a day").

A path mission may be started when it is the learner's next step, or done already (a retry), in a
set that is open: reached, and not closed for Plus or until tomorrow. Anything off the learner's path (free
practice, another level) needs Plus. A VIP learner may start anything. Placement has its own allowance
(`billing.quota.placement_allowed`).
"""

import uuid
from datetime import datetime

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.clock import Clock
from app.modules.billing.quota import placement_allowed
from app.modules.curriculum.access import PLUS, set_access
from app.modules.curriculum.service import path_for
from app.modules.identity.models import User
from app.modules.mission.runs import MissionRun
from app.modules.mission.script import PLACEMENT_TASK_ID
from app.modules.placement.models import LearnerLevel

LOCKED = "locked"  # a set the learner has not reached


async def start_refusal(
    session: AsyncSession,
    user_id: uuid.UUID,
    now: datetime,
    *,
    task_id: str | None = None,
    writing_task_id: str | None = None,
) -> str | None:
    """None when the learner may start the speaking task or writing task; else why not: "plus", "tomorrow"
    or "locked"."""
    access = await set_access(session, user_id, now)
    if access.vip:
        return None
    level = await session.scalar(select(LearnerLevel.level).where(LearnerLevel.user_id == user_id))
    if level is not None:
        path = await path_for(session, user_id, level, writing=True, access=access, details=False)
        for unit in path["units"]:
            for mission in unit["missions"]:
                on_it = (task_id is not None and mission["task_id"] == task_id) or (
                    writing_task_id is not None and mission.get("writing_task_id") == writing_task_id
                )
                if on_it:
                    if unit["lock"] or not unit["open"]:
                        return unit["lock"] or LOCKED
                    # One step at a time: the step to do now, or one already done (a retry).
                    return None if mission["state"] in ("now", "done") else LOCKED
    return None if access.plus else PLUS


async def _plus_or_vip(session: AsyncSession, user_id: uuid.UUID, now: datetime) -> bool:
    access = await set_access(session, user_id, now)
    return access.plus or access.vip


class DbQuotaGate:
    """The mission socket's gate (`mission.session.QuotaGate`). `allows` is a read-only check when a mission
    starts; `claim` is the binding one at the first turn."""

    def __init__(self, sessionmaker: async_sessionmaker[AsyncSession], clock: Clock) -> None:
        self._sessionmaker = sessionmaker
        self._clock = clock

    async def allows(self, user_id: uuid.UUID, task_id: str) -> bool:
        now = self._clock()
        async with self._sessionmaker() as session:
            if task_id == PLACEMENT_TASK_ID:
                return await placement_allowed(session, user_id, now)
            return await start_refusal(session, user_id, now, task_id=task_id) is None

    async def claim(self, user_id: uuid.UUID, task_id: str, run_id: uuid.UUID | None) -> bool:
        """Counts `run_id` once the gate allows it. A run that was never recorded is refused, unless the
        learner has Plus or VIP (nothing to count for them)."""
        now = self._clock()
        async with self._sessionmaker() as session:
            await session.execute(select(User.id).where(User.id == user_id).with_for_update())
            if task_id == PLACEMENT_TASK_ID:
                if run_id is None or not await placement_allowed(session, user_id, now, run_id):
                    return False
            elif await start_refusal(session, user_id, now, task_id=task_id) is not None:
                return False
            elif run_id is None and not await _plus_or_vip(session, user_id, now):
                # A run that was never recorded is spoken only by those with no limit to keep.
                return False
            if run_id is not None:
                await session.execute(
                    update(MissionRun)
                    .where(MissionRun.id == run_id, MissionRun.counted_at.is_(None))
                    .values(counted_at=now)
                )
            await session.commit()
        return True
