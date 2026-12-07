"""Account deletion: the account is closed at once; the erase job removes the data."""

import logging
from datetime import datetime

from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.assessment.queue import PurgeQueue
from app.modules.identity.models import RefreshToken, User

logger = logging.getLogger("uyren.account")


async def close_account(session: AsyncSession, user: User, queue: PurgeQueue, now: datetime) -> None:
    """Closes the account now (every token stops working); the erase job removes the data."""
    user.deleted_at = now
    await session.execute(
        update(RefreshToken)
        .where(RefreshToken.user_id == user.id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=now)
    )
    await session.commit()
    try:
        await queue.enqueue_purge(user.id)
    except Exception:
        logger.warning(
            "Could not enqueue the purge of user %s; the sweeper will retry", user.id, exc_info=True
        )
