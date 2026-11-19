"""Invite codes for the closed beta (docs/beta-v1.md): creating them, and the sign-up gate.

The gate runs before the sign-in code is checked and takes one use under a lock on the invite row, in the
same transaction that creates the account: two learners racing for the last use are served one after the
other, and a failed sign-in rolls the use back.
"""

import secrets
import uuid
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import AppError
from app.core.ratelimit import HOUR_S, REDIS_DOWN, count, network_bucket
from app.modules.beta.models import CODE_LENGTH, Invite, InviteUse

ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no 0/O/1/I
ACTIVE, REVOKED, EXPIRED, USED_UP = "active", "revoked", "expired", "used up"
_CREATE_TRIES = 5

__all__ = ["ALPHABET", "CODE_LENGTH", "InviteGate", "create_invite", "invite_state", "normalize_code"]


def new_code() -> str:
    return "".join(secrets.choice(ALPHABET) for _ in range(CODE_LENGTH))


def normalize_code(raw: str) -> str:
    """Case-insensitive; spaces and dashes (as people retype a printed code) are ignored."""
    return raw.strip().upper().replace(" ", "").replace("-", "")


def is_well_formed(code: str) -> bool:
    return len(code) == CODE_LENGTH and all(c in ALPHABET for c in code)


def invite_state(invite: Invite, now: datetime) -> str:
    if invite.revoked_at is not None:
        return REVOKED
    if invite.expires_at <= now:
        return EXPIRED
    if invite.uses >= invite.max_uses:
        return USED_UP
    return ACTIVE


async def create_invite(
    session: AsyncSession, uses: int, days: int, note: str | None, now: datetime
) -> Invite:
    for _ in range(_CREATE_TRIES):
        invite = Invite(
            code=new_code(),
            max_uses=uses,
            uses=0,
            expires_at=now + timedelta(days=days),
            note=note,
            created_at=now,
        )
        session.add(invite)
        try:
            await session.commit()
        except IntegrityError:  # the code already exists (1 in ~10^12): draw another
            await session.rollback()
            continue
        return invite
    raise RuntimeError("could not draw an unused invite code")


def _required() -> AppError:
    return AppError("invite_required", "An invite code is needed to join the beta.", 403)


def _invalid() -> AppError:
    return AppError("invite_invalid", "This invite code is not valid.", 403)


class InviteGate:
    def __init__(self, redis: Any, settings: Settings) -> None:
        self._redis = redis
        self._settings = settings

    def _wrong_key(self, ip: str) -> str:
        """Wrong codes are counted per /24 (IPv6 /64): guessing from neighbouring addresses shares a budget.
        Carriers put many learners behind one address (CGNAT), so 20 wrong codes from one network lock
        sign-up for everyone there for up to an hour; existing learners are never affected."""
        return f"rl:invite_wrong:net:{network_bucket(ip)}"

    async def take(self, session: AsyncSession, raw_code: str | None, ip: str, now: datetime) -> uuid.UUID:
        """Takes one use of the invite for a new account (not committed: the caller's transaction does).
        Raises `invite_required`, `invite_invalid`, `rate_limited` after too many wrong codes, or
        `signup_unavailable` (503) when Redis cannot be reached (sign-up fails closed)."""
        if not raw_code or not raw_code.strip():
            raise _required()
        try:
            return await self._take(session, raw_code, ip, now)
        except REDIS_DOWN as exc:
            raise AppError(
                "signup_unavailable", "Joining the beta is not possible right now. Try again soon.", 503
            ) from exc

    async def _take(self, session: AsyncSession, raw_code: str, ip: str, now: datetime) -> uuid.UUID:
        limit = self._settings.invite_wrong_per_ip_per_hour
        key = self._wrong_key(ip)
        if int(await self._redis.get(key) or 0) >= limit:
            retry_after = max(await self._redis.ttl(key), 1)
            raise AppError(
                "rate_limited", "Too many wrong invite codes. Try later.", 429, retry_after_s=retry_after
            )
        code = normalize_code(raw_code)
        invite = None
        if is_well_formed(code):
            invite = await session.scalar(select(Invite).where(Invite.code == code).with_for_update())
        if invite is None or invite_state(invite, now) != ACTIVE:
            await count(self._redis, key, HOUR_S)
            raise _invalid()
        invite.uses += 1
        await session.flush()
        return invite.id

    async def give_back(self, session: AsyncSession, invite_id: uuid.UUID) -> None:
        await session.execute(update(Invite).where(Invite.id == invite_id).values(uses=Invite.uses - 1))


async def record_use(session: AsyncSession, invite_id: uuid.UUID, user_id: uuid.UUID, now: datetime) -> None:
    session.add(InviteUse(user_id=user_id, invite_id=invite_id, used_at=now))
    await session.flush()
