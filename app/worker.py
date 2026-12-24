"""Background worker: grades finished missions and sent texts, purges deleted accounts, sends push
reminders and erases learner content older than the retention period.

Run with `uv run arq app.worker.WorkerSettings`."""

import logging
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
from arq import cron
from arq.connections import RedisSettings
from arq.worker import Retry
from sqlalchemy import exists, func, or_, select

from app.core.clock import system_clock
from app.core.config import RedisOnlySettings, get_settings
from app.core.db import make_engine, make_sessionmaker
from app.core.logs import quiet_http_logs
from app.modules.account.purge import purge_user
from app.modules.assessment import models as _assessment_models  # noqa: F401  (register tables)
from app.modules.assessment.claude import build_grader
from app.modules.assessment.models import QUEUED, RUNNING, Assessment
from app.modules.assessment.pipeline import (
    assess_run,
    close_placement_assessments,
    mark_partial,
    queue_assessment,
)
from app.modules.assessment.queue import ArqGradingQueue
from app.modules.assessment.stub import StubGrader
from app.modules.consent import models as _consent_models  # noqa: F401
from app.modules.content import models as _content_models  # noqa: F401
from app.modules.content import writing_models as _writing_content_models  # noqa: F401
from app.modules.content.client import TilmateClient
from app.modules.curriculum import models as _curriculum_models  # noqa: F401
from app.modules.identity.apple_tokens import build_apple_tokens
from app.modules.identity.models import User
from app.modules.library import models as _library_models  # noqa: F401  (register tables)
from app.modules.library.sync import sync_library
from app.modules.mission.runs import AccountClosed, MissionRun
from app.modules.mission.script import PLACEMENT_TASK_ID
from app.modules.placement.models import LearnerLevel
from app.modules.placement.service import finish_placement
from app.modules.reminders import models as _reminders_models  # noqa: F401
from app.modules.reminders.factory import build_push_senders
from app.modules.reminders.job import JOB_TIMEOUT_S as REMINDERS_TIMEOUT_S
from app.modules.reminders.job import send_reminders
from app.modules.remote.firebase import build_remote_source
from app.modules.remote.service import refresh
from app.modules.retention.erase import erase_expired
from app.modules.speech.audio_store import LocalAudioStore
from app.modules.speech.factory import build_scorer, build_transcriber
from app.modules.writing import models as _writing_models  # noqa: F401
from app.modules.writing.claude import build_writing_grader
from app.modules.writing.models import FAILED as WRITING_FAILED
from app.modules.writing.models import QUEUED as WRITING_QUEUED
from app.modules.writing.pipeline import grade_attempt, mark_failed, requeue, stuck_attempts

logger = logging.getLogger("uyren.worker")
quiet_http_logs()  # at import: arq configures logging before startup runs
MAX_TRIES = 4
BACKOFF_S = (5, 30, 120)
JOB_TIMEOUT_S = 600  # a sent answer is transcribed and graded by vendors inside the job (docs/answers-v1.md)
# The sweeper re-queues rows that are stuck: never enqueued (Redis was down) or a job that timed out / died.
STUCK_QUEUED_AFTER = timedelta(minutes=2)
PLACEMENT_RESCORE_WITHIN = timedelta(days=1)
STUCK_RUNNING_AFTER = timedelta(seconds=JOB_TIMEOUT_S + 60)
SWEEP_BATCH = 100
PURGE_RETRY_BUCKET_S = 600
LIBRARY_SYNC_TIMEOUT_S = 1800
RETENTION_TIMEOUT_S = 3600  # a run cut short goes on the next night: every row is its own transaction


async def grade_run(ctx: dict[str, Any], run_id: str) -> str:
    try:
        return await _grade(ctx, run_id)
    except AccountClosed:
        logger.info("Run %s belongs to a deleted account; not grading it", run_id)
        return "skipped"


async def _grade(ctx: dict[str, Any], run_id: str) -> str:
    sessionmaker, clock = ctx["sessionmaker"], ctx["clock"]
    try:
        async with sessionmaker() as session:
            report = await assess_run(
                session,
                uuid.UUID(run_id),
                ctx["grader"],
                ctx["scorer"],
                ctx["audio"],
                clock(),
                transcriber=ctx.get("transcriber"),
            )
        return report.status if report is not None else "skipped"
    except AccountClosed:
        raise
    except Exception:
        attempt = ctx["job_try"]
        logger.exception("Grading run %s failed (attempt %s of %s)", run_id, attempt, MAX_TRIES)
        if attempt < MAX_TRIES:
            raise Retry(defer=BACKOFF_S[attempt - 1]) from None
        async with sessionmaker() as session:
            partial = await mark_partial(session, uuid.UUID(run_id), clock())
        return partial.status if partial is not None else "skipped"


async def _adopt_orphans(session: Any, now: datetime) -> int:
    """Finished runs that never got an assessment row (the DB failed right after the mission) get one now."""
    orphans = (
        await session.scalars(
            select(MissionRun.id)
            .join(User, User.id == MissionRun.user_id)
            .outerjoin(Assessment, Assessment.run_id == MissionRun.id)
            .where(
                User.deleted_at.is_(None),  # a deleted learner's runs are erased, never graded
                MissionRun.finished_at.is_not(None),
                MissionRun.finished_at < now - STUCK_QUEUED_AFTER,
                MissionRun.tilmate_task_id != PLACEMENT_TASK_ID,  # level checks are never graded
                Assessment.id.is_(None),
            )
            .limit(SWEEP_BATCH)
        )
    ).all()
    for run_id in orphans:
        # Back-dated so the same sweep sees it as stuck and enqueues it.
        await queue_assessment(session, run_id, now - STUCK_QUEUED_AFTER - timedelta(seconds=1))
    return len(orphans)


async def _rescore_placements(session: Any, now: datetime) -> int:
    """Recent level checks whose level was never written (the write failed at finish) get it now."""
    lost = (
        await session.scalars(
            select(MissionRun.id)
            .join(User, User.id == MissionRun.user_id)
            .outerjoin(LearnerLevel, LearnerLevel.user_id == MissionRun.user_id)
            .where(
                User.deleted_at.is_(None),
                MissionRun.tilmate_task_id == PLACEMENT_TASK_ID,
                MissionRun.finished_at.is_not(None),
                MissionRun.finished_at < now - STUCK_QUEUED_AFTER,
                MissionRun.finished_at > now - PLACEMENT_RESCORE_WITHIN,
                or_(LearnerLevel.user_id.is_(None), LearnerLevel.updated_at < MissionRun.finished_at),
            )
            .limit(SWEEP_BATCH)
        )
    ).all()
    for run_id in lost:
        await finish_placement(session, run_id, now)
    return len(lost)


async def sweep_stuck(ctx: dict[str, Any]) -> dict[str, int]:
    now = ctx["clock"]()
    requeued = gave_up = 0
    async with ctx["sessionmaker"]() as session:
        closed_placement = await close_placement_assessments(session)
        await _adopt_orphans(session, now)
        await _rescore_placements(session, now)
        stuck = (
            await session.scalars(
                select(Assessment)
                .join(MissionRun, MissionRun.id == Assessment.run_id)
                .join(User, User.id == MissionRun.user_id)
                .where(
                    User.deleted_at.is_(None),
                    MissionRun.tilmate_task_id != PLACEMENT_TASK_ID,  # never graded
                    or_(
                        (Assessment.status == QUEUED) & (Assessment.updated_at < now - STUCK_QUEUED_AFTER),
                        (Assessment.status == RUNNING) & (Assessment.updated_at < now - STUCK_RUNNING_AFTER),
                    ),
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
        purges = await _requeue_purges(ctx, session, now)
    if requeued or gave_up or purges:
        logger.warning(
            "Sweeper re-queued %d stuck assessments, gave up on %d, re-queued %d purges",
            requeued,
            gave_up,
            purges,
        )
    if closed_placement:
        logger.warning("Sweeper closed %d assessments of level checks (never graded)", closed_placement)
    return {"requeued": requeued, "gave_up": gave_up, "purges": purges, "closed_placement": closed_placement}


async def grade_writing(ctx: dict[str, Any], attempt_id: str) -> str:
    """Grades one sent text (docs/writing-v1.md); after the last try the attempt gives the day back."""
    sessionmaker, clock = ctx["sessionmaker"], ctx["clock"]
    try:
        async with sessionmaker() as session:
            return await grade_attempt(session, uuid.UUID(attempt_id), ctx["writing_grader"], clock())
    except Exception:
        attempt = ctx["job_try"]
        logger.exception("Grading text %s failed (attempt %s of %s)", attempt_id, attempt, MAX_TRIES)
        if attempt < MAX_TRIES:
            async with sessionmaker() as session:
                await requeue(session, uuid.UUID(attempt_id), clock())
            raise Retry(defer=BACKOFF_S[attempt - 1]) from None
        async with sessionmaker() as session:
            await mark_failed(session, uuid.UUID(attempt_id), clock())
        return WRITING_FAILED


async def sweep_writing(ctx: dict[str, Any]) -> dict[str, int]:
    """Texts never picked up or whose job died are queued again; after the last try they fail."""
    now = ctx["clock"]()
    requeued = failed = 0
    async with ctx["sessionmaker"]() as session:
        for attempt in await stuck_attempts(session, now, SWEEP_BATCH):
            if attempt.tries >= MAX_TRIES:
                await mark_failed(session, attempt.id, now)
                failed += 1
                continue
            attempt.status, attempt.updated_at = WRITING_QUEUED, now
            await session.commit()
            await ctx["queue"].enqueue_writing(
                attempt.id, retry_tag=f"sweep{attempt.tries}-{int(now.timestamp())}"
            )
            requeued += 1
    if requeued or failed:
        logger.warning("Writing sweeper re-queued %d stuck texts, failed %d", requeued, failed)
    return {"requeued": requeued, "failed": failed}


async def purge_user_job(ctx: dict[str, Any], user_id: str) -> str:
    async with ctx["sessionmaker"]() as session:
        await purge_user(session, uuid.UUID(user_id), ctx["audio"], ctx["clock"](), apple=ctx["apple"])
    return "purged"


async def _requeue_purges(ctx: dict[str, Any], session: Any, now: datetime) -> int:
    """Deleted accounts whose data is not (or no longer) erased are queued again: the enqueue failed, the
    job died, or a write raced the purge and left a run behind."""
    pending = (
        await session.scalars(
            select(User.id)
            .where(
                User.deleted_at.is_not(None),
                User.deleted_at < now - STUCK_QUEUED_AFTER,
                or_(User.purged_at.is_(None), exists().where(MissionRun.user_id == User.id)),
            )
            .order_by(func.random())  # those waiting for Apple (account/purge.py) must not crowd out the rest
            .limit(SWEEP_BATCH)
        )
    ).all()
    # One job id per user per bucket, so a purge still running is not started again every minute.
    tag = f"sweep-{int(now.timestamp()) // PURGE_RETRY_BUCKET_S}"
    queued = 0
    for user_id in pending:
        try:
            await ctx["queue"].enqueue_purge(user_id, retry_tag=tag)
            queued += 1
        except Exception:
            logger.warning("Could not re-queue the purge of user %s", user_id, exc_info=True)
    return queued


def _grader(settings: Any) -> Any:
    grader = build_grader(settings)
    if settings.env == "prod" and isinstance(grader, StubGrader):
        logger.warning("UYREN_ANTHROPIC_API_KEY is not set: reports come from the stub grader (provisional)")
    return grader


async def sync_library_job(ctx: dict[str, Any]) -> list[str]:
    """Nightly: copy tilmate's practice content if it changed (grammar and vocabulary weekly)."""
    client = TilmateClient.create(get_settings().tilmate_url, timeout_s=60)
    try:
        async with ctx["sessionmaker"]() as session:
            results = await sync_library(session, client, ctx["clock"]())
    finally:
        await client.aclose()
    return [f"{r.source}:{r.version}:{r.written}w/{r.retired}r" for r in results if r.changed]


async def erase_expired_job(ctx: dict[str, Any]) -> dict[str, int]:
    """Nightly: erases learner content older than the retention period (docs/retention-v1.md). What failed is
    tried again after a pause; after the last try it waits for the next night, which finds it again."""
    try:
        result = await erase_expired(ctx["sessionmaker"], ctx["audio"], ctx["clock"](), ctx["retention_days"])
        summary = {**result.erased, "failed": result.failed}
    except Exception:
        logger.exception("The retention job stopped")
        summary = {"failed": 1}
    logger.info("Retention job (try %s): %s", ctx["job_try"], summary)
    if summary["failed"]:
        attempt = ctx["job_try"]
        if attempt < MAX_TRIES:
            raise Retry(defer=BACKOFF_S[attempt - 1])
        logger.error("Expired content was not fully erased after %s tries; trying the next night", attempt)
    return summary


async def refresh_remote_config(ctx: dict[str, Any]) -> str:
    """Every minute: the settings controlled from Firebase (docs/remote-config-v1.md)."""
    source = ctx["remote_source"]
    if source is None:
        return "off"
    async with ctx["sessionmaker"]() as session:
        return await refresh(session, source, ctx["clock"](), ctx["email_secret"])


async def startup(ctx: dict[str, Any]) -> None:
    settings = get_settings()
    quiet_http_logs()
    engine = make_engine(
        settings.database_url, pool_size=settings.db_pool_size, max_overflow=settings.db_max_overflow
    )
    push_client = httpx.AsyncClient(http2=True)  # APNs requires HTTP/2
    vendor_client = httpx.AsyncClient(timeout=httpx.Timeout(30.0, connect=10.0))
    ctx.update(
        vendor_client=vendor_client,
        transcriber=build_transcriber(settings, vendor_client),
        engine=engine,
        sessionmaker=make_sessionmaker(engine, honour_dev_flags=settings.env != "prod"),
        grader=_grader(settings),
        writing_grader=build_writing_grader(settings),
        scorer=build_scorer(settings, vendor_client),
        audio=LocalAudioStore(Path(settings.audio_dir)),
        clock=system_clock,
        retention_days=settings.retention_days,
        email_secret=settings.jwt_secret,
        queue=ArqGradingQueue(settings.redis_url),
        push_client=push_client,
        apple=build_apple_tokens(settings, vendor_client),
        push_senders=build_push_senders(settings, push_client),
        remote_source=build_remote_source(settings, vendor_client),
    )


async def shutdown(ctx: dict[str, Any]) -> None:
    await ctx["engine"].dispose()
    await ctx["queue"].aclose()
    await ctx["push_client"].aclose()
    await ctx["vendor_client"].aclose()


class WorkerSettings:
    functions = [grade_run, grade_writing, purge_user_job]
    cron_jobs = [
        cron(sweep_stuck, second=0),  # every minute
        cron(sweep_writing, second=30),  # every minute, between the run sweeps
        cron(refresh_remote_config, second=15, run_at_startup=True),  # every minute
        cron(send_reminders, minute=0, second=0, timeout=REMINDERS_TIMEOUT_S),  # the top of every hour
        # 21:30 UTC = 02:30 in Almaty, when nobody is learning; grammar alone is ~60 pages of 500 rows.
        cron(sync_library_job, hour=21, minute=30, second=0, timeout=LIBRARY_SYNC_TIMEOUT_S),
        # 22:30 UTC = 03:30 in Almaty, after the library sync.
        cron(erase_expired_job, hour=22, minute=30, second=0, timeout=RETENTION_TIMEOUT_S),
    ]
    on_startup = startup
    on_shutdown = shutdown
    max_tries = MAX_TRIES
    job_timeout = JOB_TIMEOUT_S
    redis_settings = RedisSettings.from_dsn(RedisOnlySettings().redis_url)  # full settings load at startup
