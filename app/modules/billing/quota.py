"""The free tier: N spoken missions per Kazakhstan day; Plus has no limit (docs/billing-v1.md).

A run counts from its first learner turn, when the mission socket *claims* the slot: the learner row is
locked, the day's claimed runs are checked, and the run is stamped `counted_at` in one transaction, so two
sockets opened together cannot both be spoken.
"""

import uuid
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.clock import Clock
from app.modules.billing.entitlements import active_plus
from app.modules.identity.models import User
from app.modules.mission.runs import MissionRun
from app.modules.mission.script import PLACEMENT_TASK_ID
from app.modules.progress.days import KZ, local_day
from app.modules.writing.models import WritingAttempt

# A mission cut off before it finished may be tried again the same day, at most this many times in all.
MAX_TRIES_PER_MISSION = 3
# The level check has its own allowance, for free and Plus learners alike (docs/placement-v1.md).
PLACEMENTS_PER_DAY = 1


def day_bounds(now: datetime) -> tuple[datetime, datetime]:
    """Start of today and of tomorrow in Almaty, as UTC moments."""
    start = datetime.combine(local_day(now), time(), tzinfo=KZ)
    return start.astimezone(UTC), (start + timedelta(days=1)).astimezone(UTC)


@dataclass(frozen=True)
class CountedRun:
    task_id: str
    finished: bool


async def counted_today(
    session: AsyncSession,
    user_id: uuid.UUID,
    now: datetime,
    exclude_run: uuid.UUID | None = None,
    placement: bool = False,
) -> list[CountedRun]:
    """Mission runs whose first turn was spoken today (Almaty), and writing attempts counted today; or, with
    `placement`, level checks."""
    start, _ = day_bounds(now)
    is_placement = MissionRun.tilmate_task_id == PLACEMENT_TASK_ID
    query = select(MissionRun.tilmate_task_id, MissionRun.finished_at).where(
        MissionRun.user_id == user_id,
        MissionRun.counted_at >= start,
        is_placement if placement else ~is_placement,
    )
    if exclude_run is not None:
        query = query.where(MissionRun.id != exclude_run)
    rows = (await session.execute(query)).all()
    runs = [CountedRun(task_id=row.tilmate_task_id, finished=row.finished_at is not None) for row in rows]
    if placement:
        return runs
    # A counted writing attempt is a mission of its own (docs/writing-v1.md): one slot each.
    texts = await session.scalars(
        select(WritingAttempt.id).where(WritingAttempt.user_id == user_id, WritingAttempt.counted_at >= start)
    )
    return runs + [CountedRun(task_id=f"writing:{attempt_id}", finished=True) for attempt_id in texts.all()]


def slots_used(runs: list[CountedRun]) -> int:
    """Each finished run uses a slot; the cut-off tries of a mission never finished share one slot."""
    by_task: dict[str, list[CountedRun]] = defaultdict(list)
    for run in runs:
        by_task[run.task_id].append(run)
    return sum(max(1, sum(r.finished for r in tries)) for tries in by_task.values())


def within_quota(runs: list[CountedRun], task_id: str, daily_limit: int) -> bool:
    tries = [r for r in runs if r.task_id == task_id]
    if tries and not any(r.finished for r in tries):
        return len(tries) < MAX_TRIES_PER_MISSION  # a restart after a lost connection
    return slots_used(runs) < daily_limit


def retry_open(runs: list[CountedRun]) -> bool:
    """Some mission spoken today was cut off before it finished and may still be tried again."""
    return any(within_quota(runs, r.task_id, 0) for r in runs if not r.finished)


async def placement_allowed(
    session: AsyncSession, user_id: uuid.UUID, now: datetime, exclude_run: uuid.UUID | None = None
) -> bool:
    """One finished level check a day; a cut-off one may be retried like a mission."""
    runs = await counted_today(session, user_id, now, exclude_run, placement=True)
    return within_quota(runs, PLACEMENT_TASK_ID, PLACEMENTS_PER_DAY)


async def quota_json(
    session: AsyncSession, user_id: uuid.UUID, now: datetime, daily_limit: int, plus: bool
) -> dict:
    runs = await counted_today(session, user_id, now)
    used = slots_used(runs)
    _, resets_at = day_bounds(now)
    return {
        "daily_limit": None if plus else daily_limit,
        "used_today": used,
        "remaining": None if plus else max(daily_limit - used, 0),
        "retry_open": not plus and retry_open(runs),
        "resets_at": resets_at.isoformat(),
    }


class DbQuotaGate:
    """`allows` is a read-only check when a mission starts; `claim` is the binding one at the first turn."""

    def __init__(
        self, sessionmaker: async_sessionmaker[AsyncSession], clock: Clock, daily_limit: int
    ) -> None:
        self._sessionmaker = sessionmaker
        self._clock = clock
        self._daily_limit = daily_limit

    async def allows(self, user_id: uuid.UUID, task_id: str) -> bool:
        now = self._clock()
        async with self._sessionmaker() as session:
            if task_id == PLACEMENT_TASK_ID:
                return await placement_allowed(session, user_id, now)
            if await active_plus(session, user_id, now) is not None:
                return True
            runs = await counted_today(session, user_id, now)
        return within_quota(runs, task_id, self._daily_limit)

    async def claim(self, user_id: uuid.UUID, task_id: str, run_id: uuid.UUID | None) -> bool:
        """Counts `run_id` against today if there is room. A free run that was never recorded is refused."""
        now = self._clock()
        async with self._sessionmaker() as session:
            await session.execute(select(User.id).where(User.id == user_id).with_for_update())
            if task_id == PLACEMENT_TASK_ID:
                if run_id is None or not await placement_allowed(session, user_id, now, run_id):
                    return False
            elif await active_plus(session, user_id, now) is None:
                if run_id is None:
                    return False
                runs = await counted_today(session, user_id, now, exclude_run=run_id)
                if not within_quota(runs, task_id, self._daily_limit):
                    return False
            if run_id is not None:
                await session.execute(
                    update(MissionRun)
                    .where(MissionRun.id == run_id, MissionRun.counted_at.is_(None))
                    .values(counted_at=now)
                )
            await session.commit()
        return True
