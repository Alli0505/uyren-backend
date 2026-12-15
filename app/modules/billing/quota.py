"""Whether a mission may be spoken: the set gate (docs/daily-sets-v1.md, "Limits") and the level check's own
daily allowance (docs/placement-v1.md).

A run is checked again at its first learner turn, when the mission socket *claims* it: the learner row is
locked, the gate is asked, and the run is stamped `counted_at` in one transaction.
"""

import uuid
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.curriculum.access import is_vip
from app.modules.mission.runs import MissionRun
from app.modules.mission.script import PLACEMENT_TASK_ID
from app.modules.progress.days import KZ, local_day
from app.modules.writing.models import WritingAttempt

# A mission cut off before it finished may be tried again the same day, at most this many times in all.
MAX_TRIES_PER_MISSION = 3
# The level check has its own allowance, for free and Plus learners alike (docs/placement-v1.md); VIP has
# no limit.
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


async def placement_allowed(
    session: AsyncSession, user_id: uuid.UUID, now: datetime, exclude_run: uuid.UUID | None = None
) -> bool:
    """One finished level check a day; a cut-off one may be retried like a mission. VIP has no limit."""
    if await is_vip(session, user_id):
        return True
    runs = await counted_today(session, user_id, now, exclude_run, placement=True)
    return within_quota(runs, PLACEMENT_TASK_ID, PLACEMENTS_PER_DAY)


def quota_json(now: datetime) -> dict:
    """There is no daily count any more (sets decide, docs/daily-sets-v1.md); this keeps older app builds,
    which read it, from ever blocking a mission themselves."""
    _, resets_at = day_bounds(now)
    return {
        "daily_limit": None,
        "used_today": 0,
        "remaining": None,
        "retry_open": False,
        "resets_at": resets_at.isoformat(),
    }
