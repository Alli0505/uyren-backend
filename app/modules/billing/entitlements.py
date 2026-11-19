"""Whether a learner has Plus right now, and until when."""

import uuid
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.billing.models import KASPI, PROMO, STORE, Entitlement


async def active_plus(session: AsyncSession, user_id: uuid.UUID, now: datetime) -> Entitlement | None:
    """The active entitlement that lasts longest, or None."""
    return await session.scalar(
        select(Entitlement)
        .where(
            Entitlement.user_id == user_id,
            Entitlement.starts_at <= now,
            Entitlement.expires_at > now,
        )
        .order_by(Entitlement.expires_at.desc())
        .limit(1)
    )


async def plus_shown(session: AsyncSession, user_id: uuid.UUID, now: datetime) -> Entitlement | None:
    """What the learner sees: if they have Plus now, the entitlement that ends last, including one bought
    ahead that starts when the current one ends (purchases stack end to end)."""
    if await active_plus(session, user_id, now) is None:
        return None
    return await session.scalar(
        select(Entitlement)
        .where(Entitlement.user_id == user_id, Entitlement.expires_at > now)
        .order_by(Entitlement.expires_at.desc())
        .limit(1)
    )


async def prepaid_ends(session: AsyncSession, user_id: uuid.UUID, now: datetime) -> datetime:
    """When the learner's prepaid Plus (Kaspi, promo) runs out; `now` if none. A new Kaspi purchase starts
    here. Store subscriptions are left out: they renew or end on their own, so stacking on them could leave
    paid days waiting behind a subscription that is refunded, or overlapping one that renews."""
    latest = await session.scalar(
        select(func.max(Entitlement.expires_at)).where(
            Entitlement.user_id == user_id,
            Entitlement.expires_at > now,
            Entitlement.source.in_((KASPI, PROMO)),
        )
    )
    return max(latest, now) if latest is not None else now


def plus_json(entitlement: Entitlement | None) -> dict | None:
    if entitlement is None:
        return None
    return {
        "source": entitlement.source,
        "product": entitlement.product,
        "expires_at": entitlement.expires_at.isoformat(),
    }


async def store_subscription_active(session: AsyncSession, user_id: uuid.UUID, now: datetime) -> bool:
    """An App Store / Google Play subscription that has not ended: deleting the account does not cancel it."""
    found = await session.scalar(
        select(Entitlement.id)
        .where(Entitlement.user_id == user_id, Entitlement.source == STORE, Entitlement.expires_at > now)
        .limit(1)
    )
    return found is not None
