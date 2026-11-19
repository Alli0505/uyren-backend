"""`GET /metrics` for Prometheus, behind a bearer token (docs/hardening-v1.md)."""

import hmac

from fastapi import APIRouter, Request, Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from app.core.config import Settings
from app.core.errors import AppError
from app.modules.ops import scrape

router = APIRouter(tags=["ops"], include_in_schema=False)


def _check_access(request: Request, settings: Settings) -> None:
    token = settings.metrics_token
    if token is None:
        if settings.env == "prod":
            raise AppError("not_found", "Not Found", 404)
        return
    scheme, _, given = request.headers.get("Authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not hmac.compare_digest(
        given.encode(), token.get_secret_value().encode()
    ):
        raise AppError("unauthorized", "Bad metrics credentials", 401)


@router.get("/metrics")
async def metrics(request: Request) -> Response:
    state = request.app.state
    _check_access(request, state.settings)
    await scrape.refresh(state.metrics, state)
    return Response(generate_latest(state.metrics.registry), media_type=CONTENT_TYPE_LATEST)
