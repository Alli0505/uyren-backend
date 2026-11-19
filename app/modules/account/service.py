"""Account deletion: confirmed with a code to the learner's phone, then the account is closed at once."""

import logging
import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.modules.assessment.queue import PurgeQueue
from app.modules.identity.models import AuthIdentity, RefreshToken, User
from app.modules.identity.otp import OtpService

logger = logging.getLogger("uyren.account")


def deletion_purpose(user_id: uuid.UUID) -> str:
    return f"delete:{user_id}"


async def _provider_of(session: AsyncSession, user: User) -> AuthIdentity | None:
    return await session.scalar(select(AuthIdentity).where(AuthIdentity.user_id == user.id))


async def request_deletion(session: AsyncSession, user: User, otp: OtpService, ip: str) -> dict[str, Any]:
    """Phone accounts confirm with an SMS code; Apple/Google accounts confirm by signing in again."""
    if user.phone is None:
        identity = await _provider_of(session, user)
        if identity is None:
            raise AppError("not_found", "This account cannot be confirmed", 404)
        return {"method": "provider", "provider": identity.provider}
    timers = await otp.request(user.phone, purpose=deletion_purpose(user.id), ip=ip, known_phone=True)
    return {"method": "code", **timers}


async def confirm_deletion(
    session: AsyncSession,
    user: User,
    code: str,
    otp: OtpService,
    queue: PurgeQueue,
    now: datetime,
    ip: str = "unknown",
) -> None:
    if user.phone is None:
        raise AppError("reauth_required", "Confirm by signing in again with Apple or Google", 409)
    await otp.verify(user.phone, code, purpose=deletion_purpose(user.id), ip=ip)
    await close_account(session, user, queue, now)


async def confirm_deletion_by_provider(
    session: AsyncSession, user: User, subject: str, provider: str, queue: PurgeQueue, now: datetime
) -> None:
    """`subject` comes from a freshly verified token; it must be this learner's own linked account."""
    identity = await _provider_of(session, user)
    if identity is None or identity.provider != provider or identity.subject != subject:
        raise AppError("social_token_invalid", "Sign in with the account you want to delete", 401)
    await close_account(session, user, queue, now)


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
