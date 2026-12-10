"""A writing attempt is checked by the set gate like a spoken one (docs/daily-sets-v1.md): its set must be
open, or, off the path, the learner must have Plus. There is no daily count of texts."""

from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.answers.service import QuotaUsed
from app.modules.curriculum.gate import start_refusal
from app.modules.mission.runs import lock_live_learner
from app.modules.writing.models import WritingAttempt


async def claim_attempt(session: AsyncSession, attempt: WritingAttempt, now: datetime) -> WritingAttempt:
    """Stores `attempt` as counted, under the learner's lock so two sends at once cannot both pass.

    Returns the stored attempt: `attempt` itself, or the one already stored under its id (a resend).
    Raises QuotaUsed (its set is not open) or AccountClosed (deleted learner), storing nothing."""
    await lock_live_learner(session, attempt.user_id, exclusive=True)
    # The same id sent twice at once: the first send won while this one waited for the lock.
    stored = await session.get(WritingAttempt, attempt.id, populate_existing=True)
    if stored is not None:
        await session.commit()  # releases the lock; nothing changed (a rollback would expire `stored`)
        return stored
    if await start_refusal(session, attempt.user_id, now, writing_task_id=attempt.task_id) is not None:
        await session.rollback()
        raise QuotaUsed("the writing task's set is not open")
    attempt.counted_at = attempt.created_at = attempt.updated_at = now
    session.add(attempt)
    await session.commit()
    return attempt
