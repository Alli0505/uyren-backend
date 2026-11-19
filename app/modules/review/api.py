"""`/v1/warmup`, `/v1/mistakes/{id}/review` and `/v1/detours/{id}/skip`: a learner acts only on their own."""

import uuid

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.core.deps import ClockDep, SessionDep
from app.core.errors import envelope
from app.core.ratelimit import HOUR_S
from app.modules.identity.deps import CurrentUser, user_limit
from app.modules.review import detours, warmup

router = APIRouter(prefix="/v1", tags=["review"])
_writes = [Depends(user_limit("review", "review_writes_per_user_per_hour", HOUR_S))]


class ReviewBody(BaseModel):
    result: warmup.Result


@router.get("/warmup")
async def get_warmup(user: CurrentUser, session: SessionDep, clock: ClockDep) -> dict:
    return envelope(await warmup.warmup(session, user.id, clock()))


@router.post("/mistakes/{mistake_id}/review", dependencies=_writes)
async def review_mistake(
    mistake_id: uuid.UUID, body: ReviewBody, user: CurrentUser, session: SessionDep, clock: ClockDep
) -> dict:
    item = await warmup.review(session, user.id, mistake_id, body.result, clock())
    return envelope({"item": item})


@router.post("/detours/{detour_id}/skip", dependencies=_writes)
async def skip_detour(detour_id: uuid.UUID, user: CurrentUser, session: SessionDep, clock: ClockDep) -> dict:
    await detours.skip(session, user.id, detour_id, clock())
    return envelope({"status": "skipped"})
