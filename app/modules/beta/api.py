"""`POST /v1/feedback`: a learner sends feedback from the app (docs/beta-v1.md)."""

import uuid
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Request, status
from pydantic import AfterValidator, BaseModel, Field, StringConstraints
from sqlalchemy import select

from app.core.deps import ClockDep, SessionDep
from app.core.errors import AppError, envelope
from app.core.ratelimit import DAY_S, REDIS_DOWN, count, redis_down
from app.modules.beta.models import Feedback
from app.modules.identity.deps import CurrentUser
from app.modules.mission.runs import MissionRun

router = APIRouter(prefix="/v1", tags=["beta"])


def _no_nul(value: str) -> str:
    """Postgres text cannot hold NUL characters: refused here instead of failing the insert."""
    if "\x00" in value:
        raise ValueError("must not contain NUL characters")
    return value


Text2000 = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000), AfterValidator(_no_nul)
]
Text64 = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64), AfterValidator(_no_nul)
]
Text32 = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=32), AfterValidator(_no_nul)
]


class FeedbackIn(BaseModel):
    text: Text2000
    rating: int | None = Field(default=None, ge=1, le=5)
    screen: Text64
    app_version: Text32
    platform: Literal["ios", "android"]
    run_id: uuid.UUID | None = None


def _limit_key(user_id: uuid.UUID) -> str:
    return f"rl:feedback:user:{user_id}"


async def _refuse_over_limit(redis: Any, user_id: uuid.UUID, limit: int) -> None:
    """Fails open when Redis is down, like the other capacity limits."""
    key = _limit_key(user_id)
    try:
        sent = int(await redis.get(key) or 0)
        retry_after = max(await redis.ttl(key), 1) if sent >= limit else 0
    except REDIS_DOWN:
        redis_down("feedback")
        return
    if sent >= limit:
        raise AppError("rate_limited", "Thank you! That is enough feedback for today.", 429, retry_after)


async def _count_sent(redis: Any, user_id: uuid.UUID) -> None:
    try:
        await count(redis, _limit_key(user_id), DAY_S)
    except REDIS_DOWN:
        redis_down("feedback")


@router.post("/feedback", status_code=status.HTTP_201_CREATED)
async def send_feedback(
    body: FeedbackIn, request: Request, user: CurrentUser, session: SessionDep, clock: ClockDep
) -> dict:
    """The daily limit is checked after validation and the run check; only stored feedback counts."""
    if body.run_id is not None:
        owner = await session.scalar(select(MissionRun.user_id).where(MissionRun.id == body.run_id))
        if owner != user.id:
            raise AppError("not_found", "No such run", 404)
    redis = request.app.state.redis
    await _refuse_over_limit(redis, user.id, request.app.state.settings.feedback_per_user_per_day)
    row = Feedback(
        user_id=user.id,
        text=body.text,
        rating=body.rating,
        screen=body.screen,
        app_version=body.app_version,
        platform=body.platform,
        run_id=body.run_id,
        created_at=clock(),
    )
    session.add(row)
    await session.commit()
    await _count_sent(redis, user.id)
    request.app.state.metrics.feedback.labels(platform=body.platform).inc()
    return envelope({"id": str(row.id)})
