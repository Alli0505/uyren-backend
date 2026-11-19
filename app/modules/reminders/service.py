"""Registering push devices and reading or changing the learner's reminder (docs/reminders-v1.md)."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.mission.runs import lock_live_learner
from app.modules.reminders.models import DEFAULT_ENABLED, DEFAULT_HOUR, PushDevice, ReminderSetting

MAX_DEVICES = 5


async def register_device(
    session: AsyncSession, user_id: uuid.UUID, token: str, platform: str, lang: str, now: datetime
) -> None:
    """Adds or refreshes the token for this learner (taking it from another account if needed), drops their
    disabled devices, then keeps the five most recently seen. Raises AccountClosed once the account is
    deleted."""
    await lock_live_learner(session, user_id, exclusive=True)  # two registrations at once keep the cap
    values = {
        "user_id": user_id,
        "platform": platform,
        "lang": lang,
        "last_seen_at": now,
        "disabled_at": None,
    }
    await session.execute(
        insert(PushDevice)
        .values(token=token, created_at=now, **values)
        .on_conflict_do_update(index_elements=[PushDevice.token], set_=values)
    )
    await session.execute(
        delete(PushDevice).where(PushDevice.user_id == user_id, PushDevice.disabled_at.is_not(None))
    )
    keep = (
        select(PushDevice.id)
        .where(PushDevice.user_id == user_id)
        .order_by(PushDevice.last_seen_at.desc(), PushDevice.created_at.desc(), PushDevice.id)
        .limit(MAX_DEVICES)
    )
    await session.execute(
        delete(PushDevice).where(PushDevice.user_id == user_id, PushDevice.id.not_in(keep.scalar_subquery()))
    )
    await session.commit()


async def unregister_device(session: AsyncSession, user_id: uuid.UUID, token: str) -> None:
    """Removes the token only if it is this learner's; an unknown token is ignored."""
    await session.execute(delete(PushDevice).where(PushDevice.user_id == user_id, PushDevice.token == token))
    await session.commit()


async def reminder_view(session: AsyncSession, user_id: uuid.UUID) -> dict[str, Any]:
    row = await session.get(ReminderSetting, user_id)
    if row is None:
        return {"enabled": DEFAULT_ENABLED, "hour": DEFAULT_HOUR}
    return {"enabled": row.enabled, "hour": row.hour}


async def save_settings(
    session: AsyncSession, user_id: uuid.UUID, enabled: bool, hour: int, now: datetime
) -> dict[str, Any]:
    """Raises AccountClosed, writing nothing, once the learner has deleted their account."""
    await lock_live_learner(session, user_id)
    values = {"enabled": enabled, "hour": hour, "updated_at": now}
    await session.execute(
        insert(ReminderSetting)
        .values(user_id=user_id, **values)
        .on_conflict_do_update(index_elements=[ReminderSetting.user_id], set_=values)
    )
    await session.commit()
    return {"enabled": enabled, "hour": hour}
