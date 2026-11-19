"""`/v1/level` and `/v1/runs/{id}/placement`: a learner reads and sets only their own."""

import uuid
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.core.deps import ClockDep, SessionDep
from app.core.errors import AppError, envelope
from app.core.ratelimit import HOUR_S
from app.modules.identity.deps import CurrentUser, user_limit
from app.modules.mission.runs import AccountClosed
from app.modules.placement.models import CHOSEN
from app.modules.placement.service import level_view, placement_result, set_level

router = APIRouter(prefix="/v1", tags=["placement"])


class LevelBody(BaseModel):
    level: Literal["A1", "A2", "B1", "B2", "C1"]


@router.get("/level")
async def get_level(user: CurrentUser, session: SessionDep, clock: ClockDep) -> dict:
    return envelope(await level_view(session, user.id, clock()))


@router.put(
    "/level", dependencies=[Depends(user_limit("profile", "profile_writes_per_user_per_hour", HOUR_S))]
)
async def put_level(body: LevelBody, user: CurrentUser, session: SessionDep, clock: ClockDep) -> dict:
    try:
        await set_level(session, user.id, body.level, CHOSEN, clock())
    except AccountClosed:
        raise AppError("token_invalid", "Sign in again.", 401) from None
    return envelope(await level_view(session, user.id, clock()))


@router.get("/runs/{run_id}/placement")
async def get_placement(run_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> dict:
    return envelope(await placement_result(session, user.id, run_id))
