"""Background worker: grades finished missions. Run with `uv run arq app.worker.WorkerSettings`."""

import logging
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from arq import cron
from arq.connections import RedisSettings
from arq.worker import Retry
from sqlalchemy import or_, select

from app.core.clock import system_clock
from app.core.config import RedisOnlySettings, get_settings
from app.core.db import make_engine, make_sessionmaker
from app.modules.assessment import models as _assessment_models  # noqa: F401  (register tables)
from app.modules.assessment.models import QUEUED, RUNNING, Assessment
from app.modules.assessment.pipeline import assess_run, mark_partial, queue_assessment
from app.modules.assessment.queue import ArqGradingQueue
from app.modules.assessment.stub import StubGrader
from app.modules.consent import models as _consent_models  # noqa: F401
from app.modules.content import models as _content_models  # noqa: F401
from app.modules.curriculum import models as _curriculum_models  # noqa: F401
from app.modules.mission.runs import MissionRun
from app.modules.speech.audio_store import LocalAudioStore

logger = logging.getLogger("uyren.worker")
MAX_TRIES = 4
BACKOFF_S = (5, 30, 120)
JOB_TIMEOUT_S = 120
# The sweeper re-queues rows that are stuck: never enqueued (Redis was down) or a job that timed out / died.
STUCK_QUEUED_AFTER = timedelta(minutes=2)
STUCK_RUNNING_AFTER = timedelta(seconds=JOB_TIMEOUT_S + 60)
SWEEP_BATCH = 100


async def grade_run(ctx: dict[str, Any], run_id: str) -> str:
    sessionmaker, clock = ctx["sessionmaker"], ctx["clock"]
    try:
        async with sessionmaker() as session:
            report = await assess_run(
                session, uuid.UUID(run_id), ctx["grader"], ctx["scorer"], ctx["audio"], clock()
            )
        return report.status
    except Exception:
        attempt = ctx["job_try"]
        logger.exception("Grading run %s failed (attempt %s of %s)", run_id, attempt, MAX_TRIES)
        if attempt < MAX_TRIES:
            raise Retry(defer=BACKOFF_S[attempt - 1]) from None
        async with sessionmaker() as session:
            return (await mark_partial(session, uuid.UUID(run_id), clock())).status


async def _adopt_orphans(session: Any, now: datetime) -> int:
    """Finished runs that never got an assessment row (the DB failed right after the mission) get one now."""
    orphans = (
        await session.scalars(
            select(MissionRun.id)
            .outerjoin(Assessment, Assessment.run_id == MissionRun.id)
            .where(
                MissionRun.finished_at.is_not(None),
                MissionRun.finished_at < now - STUCK_QUEUED_AFTER,
                Assessment.id.is_(None),
            )
            .limit(SWEEP_BATCH)
        )
    ).all()
    for run_id in orphans:
        # Back-dated so the same sweep sees it as stuck and enqueues it.
        await queue_assessment(session, run_id, now - STUCK_QUEUED_AFTER - timedelta(seconds=1))
    return len(orphans)


async def sweep_stuck(ctx: dict[str, Any]) -> dict[str, int]:
    now = ctx["clock"]()
    requeued = gave_up = 0
    async with ctx["sessionmaker"]() as session:
        await _adopt_orphans(session, now)
        stuck = (
            await session.scalars(
                select(Assessment)
                .where(
                    or_(
                        (Assessment.status == QUEUED) & (Assessment.updated_at < now - STUCK_QUEUED_AFTER),
                        (Assessment.status == RUNNING) & (Assessment.updated_at < now - STUCK_RUNNING_AFTER),
                    )
                )
                .limit(SWEEP_BATCH)
            )
        ).all()
        for row in stuck:
            if row.attempts >= MAX_TRIES:
                await mark_partial(session, row.run_id, now)
                gave_up += 1
                continue
            row.status, row.updated_at = QUEUED, now
            await session.commit()
            await ctx["queue"].enqueue(row.run_id, retry_tag=f"sweep{row.attempts}-{int(now.timestamp())}")
            requeued += 1
    if requeued or gave_up:
        logger.warning("Sweeper re-queued %d stuck assessments and gave up on %d", requeued, gave_up)
    return {"requeued": requeued, "gave_up": gave_up}


async def startup(ctx: dict[str, Any]) -> None:
    settings = get_settings()
    engine = make_engine(settings.database_url)
    ctx.update(
        engine=engine,
        sessionmaker=make_sessionmaker(engine),
        grader=StubGrader(),
        scorer=None,
        audio=LocalAudioStore(Path(settings.audio_dir)),
        clock=system_clock,
        queue=ArqGradingQueue(settings.redis_url),
    )


async def shutdown(ctx: dict[str, Any]) -> None:
    await ctx["engine"].dispose()
    await ctx["queue"].aclose()


class WorkerSettings:
    functions = [grade_run]
    cron_jobs = [cron(sweep_stuck, second=0)]  # every minute
    on_startup = startup
    on_shutdown = shutdown
    max_tries = MAX_TRIES
    job_timeout = JOB_TIMEOUT_S
    redis_settings = RedisSettings.from_dsn(RedisOnlySettings().redis_url)  # full settings load at startup
