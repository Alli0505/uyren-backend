"""History, turn audio and progress endpoints. A learner sees only their own."""

import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Path, Query, Request
from fastapi.responses import Response

from app.core.deps import ClockDep, SessionDep
from app.core.errors import AppError, envelope
from app.core.ratelimit import MINUTE_S
from app.modules.identity.deps import CurrentUser, user_limit
from app.modules.placement.levelup import level_up_if_complete
from app.modules.placement.service import learner_level_view
from app.modules.progress.history import full_history
from app.modules.progress.service import history, progress, turn_audio_key

router = APIRouter(prefix="/v1", tags=["progress"])
Level = Literal["A1", "A2", "B1", "B2", "C1"]
MAX_TURN_INDEX = 32767  # the turn index is a SMALLINT


@router.get("/runs")
async def list_runs(
    user: CurrentUser,
    session: SessionDep,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
    before: uuid.UUID | None = None,
) -> dict:
    return envelope(await history(session, user.id, limit, before))


@router.get("/history")
async def list_history(
    user: CurrentUser,
    session: SessionDep,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
    before: Annotated[str | None, Query(max_length=128)] = None,
) -> dict:
    """Every finished mission, any skill, newest first; `before` is the previous page's `next`."""
    return envelope(await full_history(session, user.id, limit, before))


@router.get(
    "/runs/{run_id}/turns/{index}/audio",
    dependencies=[Depends(user_limit("turn_audio", "turn_audio_per_user_per_minute", MINUTE_S))],
)
async def turn_audio(
    run_id: uuid.UUID,
    index: Annotated[int, Path(ge=1, le=MAX_TURN_INDEX)],
    request: Request,
    user: CurrentUser,
    session: SessionDep,
) -> Response:
    key = await turn_audio_key(session, user.id, run_id, index)
    if key is None:
        raise AppError("not_found", "No such recording", 404)
    try:
        audio = await request.app.state.audio_store.read(key)
    except (FileNotFoundError, ValueError) as exc:
        raise AppError("not_found", "No such recording", 404) from exc
    headers = {"Cache-Control": "private, max-age=3600", "X-Content-Type-Options": "nosniff"}
    return Response(content=audio, media_type="audio/wav", headers=headers)


@router.get("/progress")
async def get_progress(
    user: CurrentUser, session: SessionDep, clock: ClockDep, level: Annotated[Level, Query()] = "A1"
) -> dict:
    await level_up_if_complete(session, user.id, clock())
    data = await progress(session, user.id, level, clock())
    return envelope({**data, "learner_level": await learner_level_view(session, user.id)})
