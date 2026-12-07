"""Who gets a reminder this hour, and which one (docs/reminders-v1.md). Reads only; sending is the job's."""

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from itertools import groupby
from typing import Any

from sqlalchemy import ColumnElement, exists, func, or_, select, true
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.billing.quota import day_bounds
from app.modules.identity.models import User
from app.modules.mission.runs import MissionRun
from app.modules.progress.days import KZ, Streak, local_day, streaks
from app.modules.progress.service import recent_finished_days, streak_of
from app.modules.reminders.models import (
    DEFAULT_ENABLED,
    DEFAULT_HOUR,
    DEFAULT_LANG,
    PushDevice,
    ReminderSent,
    ReminderSetting,
)
from app.modules.reminders.push import PushMessage
from app.modules.review.warmup import due_counts
from app.modules.writing.models import WritingAttempt

WARMUP, STREAK, DAILY = "warmup", "streak", "daily"
MIN_STREAK = 2
# Learners are read and sent to in pages of this many.
BATCH_SIZE = 500
# Streaks are read from this many recent days; a longer one is then read in full.
STREAK_LOOKBACK_DAYS = 31
TITLE = "Uyren"
ROUTES = {WARMUP: "/warmup", STREAK: "/home/today", DAILY: "/home/today"}
# Drafts for native review. `{n}`: due fixes (warmup) or streak days (streak).
TEXTS = {
    WARMUP: {
        "en": "Say it again: {n} fixes are waiting for you",
        "kk": "Қайта айт: {n} түзету сізді күтіп тұр",
        "ru": "Повтори: вас ждут исправления ({n})",
    },
    STREAK: {
        "en": "{n} days in a row! Talk to Dana today too",
        "kk": "{n} күн қатарынан! Бүгін де Данамен сөйлесіңіз",
        "ru": "Серия {n} дн. подряд — поговорите с Даной и сегодня",
    },
    DAILY: {
        "en": "Today's mission is ready. Dana is waiting for you",
        "kk": "Бүгінгі миссия дайын. Дана сізді күтеді",
        "ru": "Миссия дня готова. Дана ждёт вас",
    },
}


@dataclass(frozen=True)
class Device:
    id: uuid.UUID
    token: str
    platform: str
    lang: str


@dataclass(frozen=True)
class DueReminder:
    user_id: uuid.UUID
    kind: str
    count: int
    devices: tuple[Device, ...]


def message_for(kind: str, count: int, lang: str) -> PushMessage:
    return PushMessage(
        title=TITLE,
        body=(TEXTS[kind].get(lang) or TEXTS[kind][DEFAULT_LANG]).format(n=count),
        data={"kind": kind, "route": ROUTES[kind]},
    )


def spoke_today(user_id: Any, now: datetime) -> ColumnElement[bool]:
    """Any run counted since the start of today (Almaty): a mission or a level check, or a text sent today
    (it took the day's mission, docs/writing-v1.md)."""
    start_of_day, _ = day_bounds(now)
    spoke = exists().where(MissionRun.user_id == user_id, MissionRun.counted_at >= start_of_day)
    wrote = exists().where(WritingAttempt.user_id == user_id, WritingAttempt.counted_at >= start_of_day)
    return or_(spoke, wrote)


async def _streaks(
    session: AsyncSession, user_ids: list[uuid.UUID], now: datetime
) -> dict[uuid.UUID, Streak]:
    """Streaks from the last few weeks in one query; only a streak that reaches the window's edge is read
    in full."""
    today = local_day(now)
    start_of_day, _ = day_bounds(now)
    days = await recent_finished_days(session, user_ids, start_of_day - timedelta(days=STREAK_LOOKBACK_DAYS))
    result = {}
    for user_id in user_ids:
        streak = streaks(days.get(user_id, set()), today)
        if streak.days >= STREAK_LOOKBACK_DAYS:
            streak = await streak_of(session, user_id, now)
        result[user_id] = streak
    return result


def _kind(fixes: int, streak: Streak) -> tuple[str, int]:
    """The first message that applies: due fixes, then a streak that would break today, then the daily."""
    if fixes:
        return WARMUP, fixes
    if streak.days >= MIN_STREAK and not streak.today_done:
        return STREAK, streak.days
    return DAILY, 0


async def _learners(
    session: AsyncSession, now: datetime, after: uuid.UUID | None, limit: int
) -> list[uuid.UUID]:
    active_device = exists().where(PushDevice.user_id == User.id, PushDevice.disabled_at.is_(None))
    reminded_today = exists().where(ReminderSent.user_id == User.id, ReminderSent.day == local_day(now))
    query = (
        select(User.id)
        .outerjoin(ReminderSetting, ReminderSetting.user_id == User.id)
        .where(
            User.deleted_at.is_(None),
            func.coalesce(ReminderSetting.enabled, DEFAULT_ENABLED) == true(),
            func.coalesce(ReminderSetting.hour, DEFAULT_HOUR) == now.astimezone(KZ).hour,
            active_device,
            ~spoke_today(User.id, now),
            ~reminded_today,
        )
        .order_by(User.id)
        .limit(limit)
    )
    if after is not None:
        query = query.where(User.id > after)
    return list((await session.scalars(query)).all())


async def due_reminders(
    session: AsyncSession, now: datetime, *, after: uuid.UUID | None = None, limit: int = BATCH_SIZE
) -> list[DueReminder]:
    """Up to `limit` learners (by id, after `after`) whose chosen hour is now (Almaty), with an active
    device, not deleted, not reminded today and who have not spoken today. A fixed number of queries per
    page, however many learners it holds."""
    user_ids = await _learners(session, now, after, limit)
    if not user_ids:
        return []
    rows = await session.execute(
        select(PushDevice.user_id, PushDevice.id, PushDevice.token, PushDevice.platform, PushDevice.lang)
        .where(PushDevice.user_id.in_(user_ids), PushDevice.disabled_at.is_(None))
        .order_by(PushDevice.user_id, PushDevice.created_at, PushDevice.id)
    )
    devices = {
        user_id: tuple(Device(*row[1:]) for row in user_rows)
        for user_id, user_rows in groupby(rows, key=lambda row: row[0])
    }
    fixes = await due_counts(session, user_ids, now)
    streak = await _streaks(session, user_ids, now)
    due = []
    for user_id in user_ids:
        kind, count = _kind(fixes.get(user_id, 0), streak[user_id])
        due.append(DueReminder(user_id, kind, count, devices.get(user_id, ())))
    return due
