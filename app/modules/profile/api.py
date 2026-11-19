"""`/v1/profile`: a learner reads and writes only their own."""

from fastapi import APIRouter, Depends

from app.core.deps import ClockDep, SessionDep
from app.core.errors import AppError, envelope
from app.core.ratelimit import HOUR_S
from app.modules.identity.deps import CurrentUser, user_limit
from app.modules.mission.runs import AccountClosed
from app.modules.profile.schemas import ProfileBody
from app.modules.profile.service import profile_view, save_profile

router = APIRouter(prefix="/v1", tags=["profile"])


@router.get("/profile")
async def get_profile(user: CurrentUser, session: SessionDep) -> dict:
    return envelope(await profile_view(session, user.id))


@router.put(
    "/profile", dependencies=[Depends(user_limit("profile", "profile_writes_per_user_per_hour", HOUR_S))]
)
async def put_profile(body: ProfileBody, user: CurrentUser, session: SessionDep, clock: ClockDep) -> dict:
    try:
        return envelope(await save_profile(session, user.id, body, clock()))
    except AccountClosed:
        raise AppError("token_invalid", "Sign in again.", 401) from None
