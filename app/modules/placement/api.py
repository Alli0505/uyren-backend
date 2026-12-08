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
from app.modules.placement.levelup import level_up_if_complete
from app.modules.placement.service import choose_first_level, level_view, placement_result

router = APIRouter(prefix="/v1", tags=["placement"])


class LevelBody(BaseModel):
    level: Literal["A1", "A2", "B1", "B2", "C1"]


@router.get("/level")
async def get_level(user: CurrentUser, session: SessionDep, clock: ClockDep) -> dict:
    await level_up_if_complete(session, user.id, clock())
    return envelope(await level_view(session, user.id, clock()))


@router.put(
    "/level", dependencies=[Depends(user_limit("profile", "profile_writes_per_user_per_hour", HOUR_S))]
)
async def put_level(body: LevelBody, user: CurrentUser, session: SessionDep, clock: ClockDep) -> dict:
    """The first choice, in onboarding. After that the level changes only through the level check or by
    finishing the level's path."""
    try:
        chosen = await choose_first_level(session, user.id, body.level, clock())
    except AccountClosed:
        raise AppError("token_invalid", "Sign in again.", 401) from None
    if not chosen:
        raise AppError(
            "level_locked",
            "Your level changes through the level check or by finishing every mission of your level.",
            409,
        )
    return envelope(await level_view(session, user.id, clock()))


@router.get("/runs/{run_id}/placement")
async def get_placement(run_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> dict:
    return envelope(await placement_result(session, user.id, run_id))
