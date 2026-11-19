"""Gauges computed at scrape time: the grading backlog (database) and the last reminder run (Redis)."""

import logging
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.assessment.models import QUEUED, RUNNING, Assessment
from app.modules.ops.job_stats import read_reminder_run
from app.modules.ops.metrics import ASSESSMENT_STATUSES, REMINDER_OUTCOMES, Metrics

logger = logging.getLogger("uyren.ops")
FINISHED_WINDOW = timedelta(hours=1)
OPEN = (QUEUED, RUNNING)


async def _assessment_rows(session: AsyncSession, now: datetime) -> tuple[dict[str, int], datetime | None]:
    """Counts of open assessments and those finished within the window, and the oldest open `queued_at`."""
    rows = await session.execute(
        select(Assessment.status, func.count(), func.min(Assessment.queued_at))
        .where(or_(Assessment.status.in_(OPEN), Assessment.finished_at > now - FINISHED_WINDOW))
        .group_by(Assessment.status)
    )
    counts: dict[str, int] = {}
    oldest: datetime | None = None
    for status, count, first_queued in rows.all():
        counts[status] = count
        if status in OPEN and first_queued is not None:
            oldest = first_queued if oldest is None else min(oldest, first_queued)
    return counts, oldest


async def _refresh_assessments(metrics: Metrics, sessionmaker: Any, now: datetime) -> None:
    async with sessionmaker() as session:
        counts, oldest = await _assessment_rows(session, now)
    for status in {*ASSESSMENT_STATUSES, *counts}:
        metrics.assessments.labels(status=status).set(counts.get(status, 0))
    age = (now - oldest).total_seconds() if oldest is not None else 0.0
    metrics.assessment_oldest_open.set(max(age, 0.0))


async def _refresh_reminders(metrics: Metrics, redis: Any) -> None:
    run = await read_reminder_run(redis)
    if run is None:
        return
    metrics.reminders_last_run.set(run.finished_at)
    for outcome in REMINDER_OUTCOMES:
        metrics.reminders_learners.labels(outcome=outcome).set(run.counts.get(outcome, 0))
    metrics.reminders_disabled.set(run.counts.get("disabled", 0))


async def refresh(metrics: Metrics, state: Any) -> None:
    """Updates the scrape-time gauges; a failing source is marked down and keeps its last values."""
    sources = (
        ("db", lambda: _refresh_assessments(metrics, state.sessionmaker, state.clock())),
        ("redis", lambda: _refresh_reminders(metrics, state.redis)),
    )
    for source, update in sources:
        try:
            await update()
        except Exception:
            logger.warning("Metrics source %s failed", source, exc_info=True)
            metrics.source_up.labels(source=source).set(0)
        else:
            metrics.source_up.labels(source=source).set(1)
