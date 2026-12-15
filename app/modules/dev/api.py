"""`/v1/dev/flags`: the app's Dev controls (docs/dev-flags-v1.md). Test servers only: 404 in prod."""

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict

from app.core.deps import SessionDep, SettingsDep
from app.core.errors import AppError, envelope
from app.core.ratelimit import HOUR_S
from app.modules.dev.service import flags_view, set_open_all
from app.modules.identity.deps import CurrentUser, user_limit
from app.modules.mission.runs import AccountClosed


def _not_in_prod(request: Request) -> None:
    """Runs before sign-in, so prod answers 404 to everyone and shows nothing of the route."""
    if request.app.state.settings.env == "prod":
        raise AppError("not_found", "Not Found", 404)


router = APIRouter(
    prefix="/v1/dev", tags=["dev"], dependencies=[Depends(_not_in_prod)], include_in_schema=False
)


class FlagsBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    open_all: bool


@router.get("/flags")
async def get_flags(user: CurrentUser, session: SessionDep, settings: SettingsDep) -> dict:
    return envelope(await flags_view(session, user.id, settings.env))


@router.put(
    "/flags", dependencies=[Depends(user_limit("profile", "profile_writes_per_user_per_hour", HOUR_S))]
)
async def put_flags(body: FlagsBody, user: CurrentUser, session: SessionDep, settings: SettingsDep) -> dict:
    """Only the caller's own switch. The VIP list is never changed here."""
    try:
        await set_open_all(session, user.id, body.open_all)
    except AccountClosed:
        raise AppError("token_invalid", "Sign in again.", 401) from None
    return envelope(await flags_view(session, user.id, settings.env))
