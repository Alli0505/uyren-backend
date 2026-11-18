"""Application factory. Everything shared lives on `app.state` so tests can swap it."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from redis.asyncio import Redis

from app.api import me
from app.core.clock import Clock, system_clock
from app.core.config import Settings, get_settings
from app.core.db import make_engine, make_sessionmaker
from app.core.errors import envelope, install_error_handlers
from app.modules.consent import api as consent_api
from app.modules.consent import models as _consent_models  # noqa: F401  (register tables)
from app.modules.content import models as _content_models  # noqa: F401  (register tables)
from app.modules.curriculum import api as curriculum_api
from app.modules.curriculum import models as _curriculum_models  # noqa: F401  (register tables)
from app.modules.identity import api as identity_api
from app.modules.identity.sender import LogOtpSender, OtpSender
from app.modules.mission import runs as _mission_runs  # noqa: F401  (register tables)
from app.modules.mission import ws as mission_ws
from app.modules.mission.catalog import DbCatalog, DbRecorder
from app.modules.mission.coach import ScriptedDana
from app.modules.mission.session import ActiveSessions
from app.modules.speech.factory import build_stt, build_tts


def create_app(
    settings: Settings | None = None,
    *,
    redis: Redis | None = None,
    sender: OtpSender | None = None,
    clock: Clock | None = None,
) -> FastAPI:
    settings = settings or get_settings()
    sender = sender or LogOtpSender()
    if settings.env == "prod" and isinstance(sender, LogOtpSender):
        raise RuntimeError("A real OTP sender must be configured in prod")

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        yield
        await app.state.engine.dispose()
        await app.state.redis.aclose()

    show_docs = settings.env != "prod"
    app = FastAPI(
        title="Uyren API",
        version="0.1.0",
        lifespan=lifespan,
        docs_url="/docs" if show_docs else None,
        redoc_url=None,
        openapi_url="/openapi.json" if show_docs else None,
    )
    engine = make_engine(settings.database_url)
    app.state.settings = settings
    app.state.engine = engine
    app.state.sessionmaker = make_sessionmaker(engine)
    app.state.redis = redis or Redis.from_url(settings.redis_url, decode_responses=True)
    app.state.sender = sender
    app.state.clock = clock or system_clock
    app.state.stt = build_stt(settings)
    app.state.tts = build_tts(settings)
    app.state.reply_model = ScriptedDana()
    app.state.mission_authorizer = mission_ws.make_authorizer(app.state)
    app.state.mission_limiter = ActiveSessions(per_user=2)
    app.state.mission_catalog = DbCatalog(
        app.state.sessionmaker, allow_draft_tasks=not settings.tilmate_published_only
    )
    app.state.mission_recorder = DbRecorder(app.state.sessionmaker, app.state.clock)

    install_error_handlers(app)
    app.include_router(identity_api.router)
    app.include_router(consent_api.router)
    app.include_router(me.router)
    app.include_router(mission_ws.router)
    app.include_router(curriculum_api.router)

    @app.get("/health", tags=["ops"])
    async def health() -> dict:
        return envelope({"status": "ok"})

    return app


def app_from_env() -> FastAPI:
    logging.basicConfig(level=logging.INFO)
    return create_app()
