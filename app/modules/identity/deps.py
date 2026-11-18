"""Dependencies other modules use: the auth service, the OTP service and the current user."""

from typing import Annotated

from fastapi import Depends, Request

from app.core.deps import ClockDep, RedisDep, SessionDep, SettingsDep
from app.core.errors import AppError
from app.modules.identity import repository as repo
from app.modules.identity.models import User
from app.modules.identity.otp import OtpService
from app.modules.identity.service import AuthService
from app.modules.identity.tokens import AccessTokens


def get_otp_service(request: Request, settings: SettingsDep, redis: RedisDep) -> OtpService:
    return OtpService(redis=redis, settings=settings, sender=request.app.state.sender)


OtpDep = Annotated[OtpService, Depends(get_otp_service)]


def get_auth_service(session: SessionDep, settings: SettingsDep, otp: OtpDep, clock: ClockDep) -> AuthService:
    return AuthService(session=session, settings=settings, otp=otp, clock=clock)


async def current_user(request: Request, session: SessionDep, settings: SettingsDep, clock: ClockDep) -> User:
    header = request.headers.get("Authorization", "")
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise AppError("token_invalid", "Sign in again.", 401)
    user = await repo.get_user(session, AccessTokens(settings, clock).decode(token))
    if user is None:
        raise AppError("token_invalid", "Sign in again.", 401)
    return user


AuthDep = Annotated[AuthService, Depends(get_auth_service)]
CurrentUser = Annotated[User, Depends(current_user)]
