"""Dependencies other modules use: the auth service, the sign-in limiter and the current user."""

from typing import Annotated

from fastapi import Depends, Request

from app.core.deps import ClockDep, RedisDep, SessionDep, SettingsDep
from app.core.errors import AppError
from app.core.ratelimit import MINUTE_S, enforce
from app.modules.beta.invites import InviteGate
from app.modules.identity import repository as repo
from app.modules.identity.limits import SignInLimiter
from app.modules.identity.models import User
from app.modules.identity.service import AuthService
from app.modules.identity.tokens import AccessTokens


def get_sign_in_limiter(settings: SettingsDep, redis: RedisDep) -> SignInLimiter:
    return SignInLimiter(redis=redis, settings=settings)


SignInLimitsDep = Annotated[SignInLimiter, Depends(get_sign_in_limiter)]


def get_auth_service(
    session: SessionDep, settings: SettingsDep, limits: SignInLimitsDep, clock: ClockDep, redis: RedisDep
) -> AuthService:
    invites = InviteGate(redis, settings)
    return AuthService(session=session, settings=settings, limits=limits, clock=clock, invites=invites)


async def current_user(request: Request, session: SessionDep, settings: SettingsDep, clock: ClockDep) -> User:
    header = request.headers.get("Authorization", "")
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise AppError("token_invalid", "Sign in again.", 401)
    user = await repo.get_user(session, AccessTokens(settings, clock).decode(token))
    if user is None:
        raise AppError("token_invalid", "Sign in again.", 401)
    # Authenticated reads, per learner (not per address: carriers share addresses). Polled endpoints have
    # their own bucket (`polling`).
    if request.method == "GET" and not getattr(request.state, "polling", False):
        limit = settings.reads_per_user_per_minute
        await enforce(request.app.state.redis, f"rl:reads:user:{user.id}", limit, MINUTE_S, fail_open=True)
    return user


def user_limit(name: str, setting: str, window_s: int):
    """A dependency: at most `settings.<setting>` requests per signed-in learner per window (open if Redis is
    down)."""

    async def limited(request: Request, user: Annotated[User, Depends(current_user)]) -> None:
        limit = getattr(request.app.state.settings, setting)
        key = f"rl:{name}:user:{user.id}"
        await enforce(request.app.state.redis, key, limit, window_s, fail_open=True)

    return limited


def _mark_polling(request: Request) -> None:
    request.state.polling = True


def own_read_bucket(name: str, setting: str, window_s: int) -> list:
    """Route dependencies for a GET the app calls often: its own per-learner bucket instead of the general
    read limit."""
    return [Depends(_mark_polling), Depends(user_limit(name, setting, window_s))]


# For endpoints the app polls (a report every 2 s).
POLLING = own_read_bucket("polls", "polls_per_user_per_minute", MINUTE_S)


AuthDep = Annotated[AuthService, Depends(get_auth_service)]
CurrentUser = Annotated[User, Depends(current_user)]
