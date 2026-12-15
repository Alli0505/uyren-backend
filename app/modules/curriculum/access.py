"""Which sets a learner may work on (docs/daily-sets-v1.md, "Limits: one set a day").

One new set a day on every plan; a learner without Plus has only the first set of a level; a VIP learner has
every set and every mission of every level at once, in any order. On a test server a learner who turned on
"open everything" (`users.dev_open`, docs/dev-flags-v1.md) counts as VIP; prod ignores that flag. A set is
closed by a `lock`: "plus" (needs Plus) or "tomorrow" (opens at the next midnight, Kazakhstan time).
"""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import HONOUR_DEV_FLAGS
from app.modules.billing.entitlements import active_plus
from app.modules.identity.models import User
from app.modules.progress.days import KZ, local_day

PLUS, TOMORROW = "plus", "tomorrow"
FREE_SET = 1  # the position of the one set a learner without Plus may do


@dataclass(frozen=True)
class SetAccess:
    vip: bool
    plus: bool
    now: datetime


def dev_flags_honoured(session: AsyncSession) -> bool:
    """Whether learners' dev flags count in this session: outside prod only (`make_sessionmaker`)."""
    return bool(session.info.get(HONOUR_DEV_FLAGS, False))


async def is_vip(session: AsyncSession, user_id: uuid.UUID) -> bool:
    """Everything is open to the learner: on the private VIP list (the `vip` flag, set only by
    `scripts/vip.py` on the server), or, on a test server, with their own dev flag `dev_open` on."""
    row = (await session.execute(select(User.vip, User.dev_open).where(User.id == user_id))).first()
    if row is None:
        return False
    return bool(row.vip or (row.dev_open and dev_flags_honoured(session)))


async def set_access(session: AsyncSession, user_id: uuid.UUID, now: datetime) -> SetAccess:
    vip = await is_vip(session, user_id)
    plus = await active_plus(session, user_id, now) is not None
    return SetAccess(vip=vip, plus=plus, now=now)


def next_midnight(now: datetime) -> datetime:
    """The start of tomorrow in Almaty, as a UTC moment."""
    return datetime.combine(local_day(now) + timedelta(days=1), time(), tzinfo=KZ).astimezone(UTC)


def same_day(a: datetime, b: datetime) -> bool:
    return local_day(a) == local_day(b)


def set_lock(
    position: int, has_done: bool, reachable: bool, access: SetAccess, passed_today: bool
) -> str | None:
    """Why a set is closed, or None. `reachable`: the set before it is passed (or it is first, or already
    begun); `passed_today`: the learner passed some set today. A set already begun is never put off."""
    if access.vip:
        return None
    if not access.plus and position != FREE_SET:
        return PLUS
    if reachable and not has_done and passed_today:
        return TOMORROW
    return None
