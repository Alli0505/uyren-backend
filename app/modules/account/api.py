"""`POST /v1/me/delete`: a signed-in learner deletes their own account with one request."""

from fastapi import APIRouter, Depends, Request

from app.core.deps import ClockDep, SessionDep
from app.core.errors import envelope
from app.core.ratelimit import HOUR_S
from app.modules.account.service import close_account
from app.modules.identity.deps import CurrentUser, user_limit

router = APIRouter(prefix="/v1/me", tags=["account"])


@router.post(
    "/delete",
    dependencies=[Depends(user_limit("deletion", "deletion_requests_per_user_per_hour", HOUR_S))],
)
async def delete(request: Request, user: CurrentUser, session: SessionDep, clock: ClockDep) -> dict:
    """The app asks "are you sure?" before calling this: there is no second step on the server."""
    await close_account(session, user, request.app.state.purge_queue, clock())
    return envelope({"status": "deleted"})
