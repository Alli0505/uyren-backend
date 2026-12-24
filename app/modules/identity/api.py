"""HTTP endpoints for Apple/Google sign-in and session tokens."""

from fastapi import APIRouter, Depends, Request

from app.core.deps import client_ip, ip_limit
from app.core.errors import envelope
from app.core.ratelimit import MINUTE_S
from app.modules.identity.deps import AuthDep, SignInLimitsDep
from app.modules.identity.schemas import RefreshIn, SocialIn

router = APIRouter(prefix="/v1/auth", tags=["auth"])
# Refresh is not limited: it needs a valid, unused token, and the app signs out on 429. Logout: a flood guard.
_logout_limit = Depends(ip_limit("auth_logout", "auth_logout_per_ip_per_minute", MINUTE_S))


@router.post("/social")
async def social(body: SocialIn, request: Request, auth: AuthDep, limits: SignInLimitsDep) -> dict:
    ip = client_ip(request)
    await limits.limit_social(ip)
    account = await request.app.state.social_verifier.verify_account(
        body.provider,
        body.id_token,
        body.nonce,
        max_age_s=request.app.state.settings.social_sign_in_max_age_s,
    )
    pair = await auth.social_sign_in(
        body.provider, account.subject, ip=ip, invite_code=body.invite_code, email=account.email
    )
    # After the sign-in: the code works once, and a refused sign-in (no invite yet) is sent again with it.
    apple = request.app.state.apple_tokens
    if body.provider == "apple" and body.authorization_code and apple is not None:
        await auth.keep_apple_token(apple, account.subject, body.authorization_code)
    return envelope(pair.model_dump(mode="json"))


@router.post("/refresh")
async def refresh(body: RefreshIn, auth: AuthDep) -> dict:
    return envelope((await auth.refresh(body.refresh_token)).model_dump(mode="json"))


@router.post("/logout", dependencies=[_logout_limit])
async def logout(body: RefreshIn, auth: AuthDep) -> dict:
    await auth.logout(body.refresh_token)
    return envelope(None)
