"""`/v1/devices` and `/v1/reminders`: a learner registers their own devices and sets their own reminder."""

import re
from typing import Annotated, Literal

from fastapi import APIRouter, Response, status
from pydantic import BaseModel, Field, StrictBool, model_validator

from app.core.deps import ClockDep, SessionDep
from app.core.errors import AppError, envelope
from app.modules.identity.deps import CurrentUser
from app.modules.mission.runs import AccountClosed
from app.modules.reminders import service
from app.modules.reminders.models import EARLIEST_HOUR, LATEST_HOUR, TOKEN_MAX_LENGTH

router = APIRouter(prefix="/v1", tags=["reminders"])

Token = Annotated[str, Field(min_length=1, max_length=TOKEN_MAX_LENGTH)]
# APNs device tokens are hex (32 bytes today; Apple says they may grow). FCM tokens are URL-safe text.
TOKEN_PATTERNS = {
    "ios": re.compile(r"[0-9A-Fa-f]{64,200}"),
    "android": re.compile(rf"[A-Za-z0-9_:\-]{{1,{TOKEN_MAX_LENGTH}}}"),
}


class DeviceBody(BaseModel):
    token: Token
    platform: Literal["ios", "android"]
    lang: Literal["kk", "ru"]

    @model_validator(mode="after")
    def _token_fits_platform(self) -> "DeviceBody":
        pattern = TOKEN_PATTERNS[self.platform]
        if not pattern.fullmatch(self.token):
            raise ValueError(f"token is not a valid {self.platform} push token")
        return self


class UnregisterBody(BaseModel):
    token: Token


class ReminderBody(BaseModel):
    enabled: StrictBool
    hour: int = Field(ge=EARLIEST_HOUR, le=LATEST_HOUR)  # no reminders at night


def _signed_out() -> AppError:
    return AppError("token_invalid", "Sign in again.", 401)


@router.put("/devices", status_code=status.HTTP_204_NO_CONTENT)
async def put_device(body: DeviceBody, user: CurrentUser, session: SessionDep, clock: ClockDep) -> Response:
    try:
        await service.register_device(session, user.id, body.token, body.platform, body.lang, clock())
    except AccountClosed:
        raise _signed_out() from None
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/devices/unregister", status_code=status.HTTP_204_NO_CONTENT)
async def unregister_device(body: UnregisterBody, user: CurrentUser, session: SessionDep) -> Response:
    await service.unregister_device(session, user.id, body.token)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/reminders")
async def get_reminders(user: CurrentUser, session: SessionDep) -> dict:
    return envelope(await service.reminder_view(session, user.id))


@router.put("/reminders")
async def put_reminders(body: ReminderBody, user: CurrentUser, session: SessionDep, clock: ClockDep) -> dict:
    try:
        return envelope(await service.save_settings(session, user.id, body.enabled, body.hour, clock()))
    except AccountClosed:
        raise _signed_out() from None
