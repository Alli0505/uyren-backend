"""The hourly arq cron job that sends due reminders.

Each learner's reminder is *claimed* before anything is sent: the learner is re-checked (live, not spoken
today) and a `reminders_sent` row is inserted, or not, if another run got there first. Only the run that
claimed it sends. If every device failed the claim is released, so nothing stays recorded. A run that dies
after claiming never sends twice.
"""

import asyncio
import logging
import uuid
from collections.abc import Mapping
from datetime import datetime
from typing import Any

from sqlalchemy import delete, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.modules.mission.runs import AccountClosed, lock_live_learner
from app.modules.ops.job_stats import publish_reminder_run
from app.modules.progress.days import local_day
from app.modules.reminders.due import BATCH_SIZE, Device, DueReminder, due_reminders, message_for, spoke_today
from app.modules.reminders.models import PushDevice, ReminderSent
from app.modules.reminders.push import PushResult, PushSender

logger = logging.getLogger("uyren.reminders")
# Learners sent to at once. Each holds a database connection only while claiming and settling.
SEND_CONCURRENCY = 32
# The run may take most of the hour; the next one starts at the top of the next hour.
JOB_TIMEOUT_S = 50 * 60
SENT, FAILED, SKIPPED, ERRORS = "sent", "failed", "skipped", "errors"

Outcome = tuple[str, int]  # (sent | failed | skipped | errors, devices disabled)


async def _claim(session: AsyncSession, due: DueReminder, now: datetime) -> uuid.UUID | None:
    """The `reminders_sent` row for today, if this run may send; None if the learner was deleted, spoke
    since being picked, or another run claimed them first."""
    try:
        await lock_live_learner(session, due.user_id)
    except AccountClosed:
        await session.rollback()
        return None
    if await session.scalar(select(spoke_today(due.user_id, now))):
        await session.rollback()
        return None
    claim = await session.scalar(
        insert(ReminderSent)
        .values(user_id=due.user_id, day=local_day(now), kind=due.kind, sent_at=now)
        .on_conflict_do_nothing(index_elements=[ReminderSent.user_id, ReminderSent.day])
        .returning(ReminderSent.id)
    )
    await session.commit()
    return claim


async def _deliver(senders: Mapping[str, PushSender], due: DueReminder, device: Device) -> PushResult:
    message = message_for(due.kind, due.count, device.lang)
    try:
        return await senders[device.platform].send(device.token, message)
    except Exception:
        logger.exception("Sending a reminder to device %s failed", device.id)
        return PushResult.FAILED


async def _settle(
    session: AsyncSession, claim: uuid.UUID, results: list[tuple[Device, PushResult]], now: datetime
) -> Outcome:
    """Disables dead tokens, and releases the claim if no device accepted the reminder."""
    dead = [device.id for device, result in results if result is PushResult.INVALID]
    if dead:
        await session.execute(update(PushDevice).where(PushDevice.id.in_(dead)).values(disabled_at=now))
    delivered = any(result is PushResult.SENT for _, result in results)
    if not delivered:
        await session.execute(delete(ReminderSent).where(ReminderSent.id == claim))
    await session.commit()
    return (SENT if delivered else FAILED), len(dead)


async def _remind(
    sessionmaker: async_sessionmaker[AsyncSession],
    senders: Mapping[str, PushSender],
    due: DueReminder,
    now: datetime,
) -> Outcome:
    async with sessionmaker() as session:
        claim = await _claim(session, due, now)
    if claim is None:
        return SKIPPED, 0
    results = [(device, await _deliver(senders, due, device)) for device in due.devices]
    async with sessionmaker() as session:
        return await _settle(session, claim, results, now)


async def _guarded(ctx: dict[str, Any], gate: asyncio.Semaphore, due: DueReminder, now: datetime) -> Outcome:
    """One learner; an error is logged and counted, never stops the run."""
    async with gate:
        try:
            return await _remind(ctx["sessionmaker"], ctx["push_senders"], due, now)
        except Exception:
            logger.exception("Reminding learner %s failed", due.user_id)
            return ERRORS, 0


async def send_reminders(ctx: dict[str, Any]) -> dict[str, int]:
    """Pages through the learners due now; returns how many were due and what happened to them
    (`due` = sent + failed + skipped + errors) and how many devices were disabled. The counts are also
    published for `/metrics` (app/modules/ops/job_stats.py)."""
    now = ctx["clock"]()
    stats = {"due": 0, SENT: 0, FAILED: 0, SKIPPED: 0, ERRORS: 0, "disabled": 0}
    gate = asyncio.Semaphore(SEND_CONCURRENCY)
    after: uuid.UUID | None = None
    while True:
        async with ctx["sessionmaker"]() as session:
            page = await due_reminders(session, now, after=after, limit=BATCH_SIZE)
        stats["due"] += len(page)
        for outcome, disabled in await asyncio.gather(*(_guarded(ctx, gate, due, now) for due in page)):
            stats[outcome] += 1
            stats["disabled"] += disabled
        if len(page) < BATCH_SIZE:
            break
        after = page[-1].user_id
    log = logger.warning if stats[ERRORS] else logger.info
    log("Reminders at %s: %s", now.isoformat(), stats)
    # arq puts its Redis pool in ctx; the API's /metrics reads the counts from there.
    await publish_reminder_run(ctx.get("redis"), ctx["clock"](), stats)
    return stats
