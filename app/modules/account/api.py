"""`/v1/me/delete/*`: a learner deletes their own account."""

from typing import Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field, model_validator

from app.core.deps import ClockDep, SessionDep, client_ip
from app.core.errors import envelope
from app.core.ratelimit import HOUR_S
from app.modules.account.service import confirm_deletion, confirm_deletion_by_provider, request_deletion
from app.modules.identity.deps import CurrentUser, OtpDep, user_limit

router = APIRouter(prefix="/v1/me/delete", tags=["account"])
PROVIDER_SIGN_IN_MAX_AGE_S = 300  # deleting with Apple/Google needs a sign-in from the last five minutes


class ConfirmIn(BaseModel):
    """Either the SMS `code`, or a fresh Apple/Google sign-in: `provider` + `id_token` (+ `nonce`)."""

    code: str | None = Field(default=None, pattern=r"^\d{6}$")
    provider: Literal["apple", "google"] | None = None
    id_token: str | None = Field(default=None, min_length=20, max_length=8192)
    nonce: str | None = Field(default=None, max_length=256)

    @model_validator(mode="after")
    def _one_way(self) -> "ConfirmIn":
        if (self.code is None) == (self.provider is None or self.id_token is None):
            raise ValueError("send either code, or provider and id_token")
        return self


@router.post(
    "/request",
    dependencies=[Depends(user_limit("deletion", "deletion_requests_per_user_per_hour", HOUR_S))],
)
async def request(request: Request, user: CurrentUser, session: SessionDep, otp: OtpDep) -> dict:
    return envelope(await request_deletion(session, user, otp, ip=client_ip(request)))


@router.post("/confirm")
async def confirm(
    body: ConfirmIn, request: Request, user: CurrentUser, session: SessionDep, otp: OtpDep, clock: ClockDep
) -> dict:
    queue = request.app.state.purge_queue
    if body.code is not None:
        await confirm_deletion(session, user, body.code, otp, queue, clock(), ip=client_ip(request))
    else:
        assert body.provider is not None and body.id_token is not None
        await otp.limit_social(client_ip(request))
        subject = await request.app.state.social_verifier.verify(
            body.provider, body.id_token, body.nonce, max_age_s=PROVIDER_SIGN_IN_MAX_AGE_S
        )
        await confirm_deletion_by_provider(session, user, subject, body.provider, queue, clock())
    return envelope({"status": "deleted"})
