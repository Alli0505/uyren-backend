"""HTTP endpoints for phone sign-in and session tokens."""

from fastapi import APIRouter, Depends, Request, status

from app.core.deps import client_ip, ip_limit, ip_limit_key
from app.core.errors import AppError, envelope
from app.core.ratelimit import HOUR_S, MINUTE_S, refund
from app.modules.identity.deps import AuthDep, OtpDep
from app.modules.identity.schemas import OtpRequestIn, OtpVerifyIn, RefreshIn, SocialIn

router = APIRouter(prefix="/v1/auth", tags=["auth"])
# Refresh is not limited: it needs a valid, unused token, and the app signs out on 429. Logout: a flood guard.
_logout_limit = Depends(ip_limit("auth_logout", "auth_logout_per_ip_per_minute", MINUTE_S))


@router.post("/otp/request", status_code=status.HTTP_202_ACCEPTED)
async def request_otp(body: OtpRequestIn, request: Request, auth: AuthDep) -> dict:
    return envelope(await auth.request_otp(body.phone, ip=client_ip(request)))


@router.post(
    "/otp/verify", dependencies=[Depends(ip_limit("otp_verify", "otp_verify_per_ip_per_hour", HOUR_S))]
)
async def verify_otp(body: OtpVerifyIn, request: Request, auth: AuthDep) -> dict:
    try:
        pair = await auth.verify_otp(
            body.phone, body.code, ip=client_ip(request), invite_code=body.invite_code
        )
    except AppError as exc:
        if exc.code == "invite_required":  # the app repeats the call with the invite: one try, not two
            await refund(request.app.state.redis, ip_limit_key("otp_verify", request))
        raise
    return envelope(pair.model_dump(mode="json"))


@router.post("/social")
async def social(body: SocialIn, request: Request, auth: AuthDep, otp: OtpDep) -> dict:
    ip = client_ip(request)
    await otp.limit_social(ip)
    subject = await request.app.state.social_verifier.verify(
        body.provider,
        body.id_token,
        body.nonce,
        max_age_s=request.app.state.settings.social_sign_in_max_age_s,
    )
    pair = await auth.social_sign_in(body.provider, subject, ip=ip, invite_code=body.invite_code)
    return envelope(pair.model_dump(mode="json"))


@router.post("/refresh")
async def refresh(body: RefreshIn, auth: AuthDep) -> dict:
    return envelope((await auth.refresh(body.refresh_token)).model_dump(mode="json"))


@router.post("/logout", dependencies=[_logout_limit])
async def logout(body: RefreshIn, auth: AuthDep) -> dict:
    await auth.logout(body.refresh_token)
    return envelope(None)
