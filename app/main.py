"""Application factory. Everything shared lives on `app.state` so tests can swap it."""

import logging
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from fastapi import FastAPI
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from app.api import me
from app.core.clock import Clock, system_clock
from app.core.config import Settings, get_settings
from app.core.db import make_engine, make_sessionmaker
from app.core.errors import envelope, install_error_handlers
from app.core.logs import quiet_http_logs
from app.modules.account import api as account_api
from app.modules.account import web as account_web
from app.modules.answers import api as answers_api
from app.modules.answers.audio import Transcoder
from app.modules.assessment import api as assessment_api
from app.modules.assessment import models as _assessment_models  # noqa: F401  (register tables)
from app.modules.assessment.pipeline import queue_assessment
from app.modules.assessment.queue import ArqGradingQueue, GradingQueue, PurgeQueue
from app.modules.beta import api as beta_api
from app.modules.beta import models as _beta_models  # noqa: F401  (register tables)
from app.modules.billing import api as billing_api
from app.modules.billing import dev_checkout
from app.modules.billing.checkout import DevCheckout
from app.modules.comprehension import api as comprehension_api
from app.modules.comprehension import models as _comprehension_models  # noqa: F401  (register tables)
from app.modules.consent import api as consent_api
from app.modules.consent import models as _consent_models  # noqa: F401  (register tables)
from app.modules.content import models as _content_models  # noqa: F401  (register tables)
from app.modules.content import writing_models as _writing_content_models  # noqa: F401
from app.modules.curriculum import api as curriculum_api
from app.modules.curriculum import models as _curriculum_models  # noqa: F401  (register tables)
from app.modules.curriculum.gate import DbQuotaGate
from app.modules.dev import api as dev_api
from app.modules.identity import api as identity_api
from app.modules.identity.apple_tokens import build_apple_tokens
from app.modules.identity.social import SocialVerifier
from app.modules.legal import api as legal_api
from app.modules.library import models as _library_models  # noqa: F401  (register tables)
from app.modules.mission import runs as _mission_runs  # noqa: F401  (register tables)
from app.modules.mission import ws as mission_ws
from app.modules.mission.catalog import DbCatalog, DbRecorder
from app.modules.mission.coach import ScriptedDana
from app.modules.mission.guards import SLOT_GRACE_S, RedisMissionGuards, RedisSessionSlots, RunLimits
from app.modules.mission.runs import MissionRun
from app.modules.mission.script import PLACEMENT_TASK_ID
from app.modules.ops import api as ops_api
from app.modules.ops.metrics import Metrics, MissionMetrics
from app.modules.ops.middleware import HttpMetricsMiddleware
from app.modules.placement import api as placement_api
from app.modules.placement import models as _placement_models  # noqa: F401  (register tables)
from app.modules.placement.service import finish_placement
from app.modules.practice import api as practice_api
from app.modules.practice import models as _practice_models  # noqa: F401  (register tables)
from app.modules.profile import api as profile_api
from app.modules.profile import models as _profile_models  # noqa: F401  (register tables)
from app.modules.progress import api as progress_api
from app.modules.reminders import api as reminders_api
from app.modules.reminders import models as _reminders_models  # noqa: F401  (register tables)
from app.modules.remote.service import remote_values
from app.modules.review import api as review_api
from app.modules.review import models as _review_models  # noqa: F401  (register tables)
from app.modules.speech.audio_store import LocalAudioStore
from app.modules.speech.factory import build_stt, build_tts
from app.modules.topics import api as topics_api
from app.modules.writing import api as writing_api
from app.modules.writing import models as _writing_models  # noqa: F401


def create_app(
    settings: Settings | None = None,
    *,
    redis: Redis | None = None,
    clock: Clock | None = None,
    grading_queue: GradingQueue | None = None,
    purge_queue: PurgeQueue | None = None,
) -> FastAPI:
    settings = settings or get_settings()
    quiet_http_logs()
    if settings.env == "prod" and settings.revenuecat_accept_sandbox:
        logging.getLogger("uyren.billing").warning(
            "UYREN_REVENUECAT_ACCEPT_SANDBOX is true: TestFlight/App Review purchases grant real Plus. "
            "Turn it off once App Review has passed."
        )

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        yield
        await app.state.engine.dispose()
        await app.state.redis.aclose()
        close_queue = getattr(app.state.grading_queue, "aclose", None)
        if close_queue is not None:
            await close_queue()
        await app.state.social_verifier.aclose()
        await apple_client.aclose()

    apple_client = httpx.AsyncClient()
    show_docs = settings.env != "prod"
    app = FastAPI(
        title="Uyren API",
        version="0.1.0",
        lifespan=lifespan,
        docs_url="/docs" if show_docs else None,
        redoc_url=None,
        openapi_url="/openapi.json" if show_docs else None,
    )
    engine = make_engine(
        settings.database_url, pool_size=settings.db_pool_size, max_overflow=settings.db_max_overflow
    )
    app.state.settings = settings
    app.state.metrics = Metrics()
    app.state.mission_observer = MissionMetrics(app.state.metrics)
    app.state.engine = engine
    app.state.sessionmaker = make_sessionmaker(engine, honour_dev_flags=settings.env != "prod")
    app.state.redis = redis or Redis.from_url(settings.redis_url, decode_responses=True)
    app.state.clock = clock or system_clock
    app.state.stt = build_stt(settings)
    app.state.tts = build_tts(settings)
    app.state.reply_model = ScriptedDana()
    app.state.mission_authorizer = mission_ws.make_authorizer(app.state)
    # Slots expire on their own a little after the longest possible run, so a dead process never leaks one.
    slot_hold_s = RunLimits().max_wall_s + SLOT_GRACE_S
    app.state.mission_limiter = RedisSessionSlots(
        app.state.redis, settings.mission_sockets_per_user, app.state.clock, slot_hold_s
    )

    async def remote_audio_minutes() -> int | None:
        try:
            async with app.state.sessionmaker() as session:
                return (await remote_values(session)).daily_audio_minutes
        except SQLAlchemyError:
            logging.getLogger("uyren.remote").warning(
                "Could not read the daily speaking limit", exc_info=True
            )
            return None  # the setting decides

    app.state.mission_guards = RedisMissionGuards(
        app.state.redis,
        lambda: app.state.settings,
        app.state.clock,
        slot_hold_s,
        daily_audio_minutes=remote_audio_minutes,
    )
    app.state.mission_quota = DbQuotaGate(app.state.sessionmaker, app.state.clock)
    app.state.checkout_provider = (
        DevCheckout(settings.public_base_url) if settings.checkout_provider == "dev" else None
    )
    app.state.mission_catalog = DbCatalog(
        app.state.sessionmaker, allow_draft_tasks=not settings.tilmate_published_only
    )
    app.state.audio_store = LocalAudioStore(Path(settings.audio_dir))
    app.state.transcoder = Transcoder()
    app.state.grading_queue = grading_queue or ArqGradingQueue(settings.redis_url)
    app.state.purge_queue = purge_queue or app.state.grading_queue
    app.state.social_verifier = SocialVerifier(
        httpx.AsyncClient(),
        settings.apple_client_ids,
        settings.google_client_ids,
        clock=app.state.clock,
        require_google_nonce=settings.google_require_nonce,
        accept_dev_tokens=settings.dev_social_sign_in,
    )

    app.state.apple_tokens = build_apple_tokens(settings, apple_client, app.state.clock)

    async def after_mission_finish(run_id: uuid.UUID) -> None:
        async with app.state.sessionmaker() as session:
            task_id = await session.scalar(select(MissionRun.tilmate_task_id).where(MissionRun.id == run_id))
            if task_id == PLACEMENT_TASK_ID:  # a level check sets the level; it is never graded
                await finish_placement(session, run_id, now=app.state.clock())
                return
            await queue_assessment(session, run_id, now=app.state.clock())
        try:
            await app.state.grading_queue.enqueue(run_id)
        except Exception:
            logging.getLogger("uyren.assessment").warning(
                "Could not enqueue grading for run %s; the sweeper will retry", run_id, exc_info=True
            )

    app.state.after_mission_finish = after_mission_finish
    app.state.mission_recorder = DbRecorder(
        app.state.sessionmaker, app.state.clock, app.state.audio_store, after_finish=after_mission_finish
    )

    install_error_handlers(app)
    app.add_middleware(HttpMetricsMiddleware, metrics=app.state.metrics)
    app.include_router(ops_api.router)
    app.include_router(identity_api.router)
    app.include_router(consent_api.router)
    app.include_router(legal_api.router)
    app.include_router(account_web.router)
    app.include_router(me.router)
    app.include_router(mission_ws.router)
    app.include_router(curriculum_api.router)
    app.include_router(writing_api.router)
    app.include_router(assessment_api.router)
    app.include_router(answers_api.router)
    app.include_router(progress_api.router)
    app.include_router(account_api.router)
    app.include_router(billing_api.router)
    app.include_router(review_api.router)
    app.include_router(practice_api.router)
    app.include_router(comprehension_api.router)
    app.include_router(placement_api.router)
    app.include_router(reminders_api.router)
    app.include_router(beta_api.router)
    app.include_router(profile_api.router)
    app.include_router(topics_api.router)
    app.include_router(dev_api.router)  # 404 in prod (docs/dev-flags-v1.md)
    if settings.checkout_provider == "dev":
        app.include_router(dev_checkout.router)

    @app.get("/health", tags=["ops"])
    async def health() -> dict:
        return envelope({"status": "ok"})

    return app


def app_from_env() -> FastAPI:
    logging.basicConfig(level=logging.INFO)
    return create_app()
