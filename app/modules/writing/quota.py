"""A writing attempt takes the day's mission like a spoken one (docs/writing-v1.md): free learners share one
mission a day across writing and speaking; Plus learners may send a fixed number of texts a day."""

from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.answers.service import QuotaUsed
from app.modules.billing.entitlements import active_plus
from app.modules.billing.quota import counted_today, day_bounds, within_quota
from app.modules.mission.runs import lock_live_learner
from app.modules.writing.models import WritingAttempt


class WritingLimit(Exception):
    """A Plus learner has sent today's maximum of texts."""


async def writing_counted_today(session: AsyncSession, attempt: WritingAttempt, now: datetime) -> int:
    start, _ = day_bounds(now)
    count = await session.scalar(
        select(func.count()).where(
            WritingAttempt.user_id == attempt.user_id, WritingAttempt.counted_at >= start
        )
    )
    return int(count or 0)


async def claim_attempt(
    session: AsyncSession, attempt: WritingAttempt, now: datetime, free_limit: int, plus_limit: int
) -> WritingAttempt:
    """Stores `attempt` as counted, under the learner's lock so two sends at once cannot both pass.

    Returns the stored attempt: `attempt` itself, or the one already stored under its id (a resend).
    Raises QuotaUsed (free), WritingLimit (Plus) or AccountClosed (deleted learner), storing nothing."""
    await lock_live_learner(session, attempt.user_id, exclusive=True)
    # The same id sent twice at once: the first send won while this one waited for the lock.
    stored = await session.get(WritingAttempt, attempt.id, populate_existing=True)
    if stored is not None:
        await session.commit()  # releases the lock; nothing changed (a rollback would expire `stored`)
        return stored
    if await active_plus(session, attempt.user_id, now) is not None:
        if await writing_counted_today(session, attempt, now) >= plus_limit:
            await session.rollback()
            raise WritingLimit("today's writing limit is reached")
    elif not within_quota(
        await counted_today(session, attempt.user_id, now), f"writing:{attempt.id}", free_limit
    ):
        await session.rollback()
        raise QuotaUsed("today's free mission is used")
    attempt.counted_at = attempt.created_at = attempt.updated_at = now
    session.add(attempt)
    await session.commit()
    return attempt
