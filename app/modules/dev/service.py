"""A learner's own dev flags (docs/dev-flags-v1.md). Only the caller's own row is ever read or written."""

import uuid
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.identity.models import User
from app.modules.mission.runs import lock_live_learner
from app.modules.remote.service import on_vip_list, remote_values


async def flags_view(session: AsyncSession, user_id: uuid.UUID, env: str) -> dict[str, Any]:
    """`open_all`: the learner's own switch as stored; `vip`: whether they are on the private VIP list."""
    row = (await session.execute(select(User.vip, User.dev_open).where(User.id == user_id))).one()
    listed = await on_vip_list(session, user_id, await remote_values(session))
    return {"open_all": bool(row.dev_open), "vip": bool(row.vip) or listed, "env": env}


async def set_open_all(session: AsyncSession, user_id: uuid.UUID, on: bool) -> None:
    """Sets the learner's own `dev_open`; never touches `vip`. Raises AccountClosed, writing nothing, for a
    deleted learner."""
    await lock_live_learner(session, user_id)
    await session.execute(update(User).where(User.id == user_id).values(dev_open=on))
    await session.commit()
