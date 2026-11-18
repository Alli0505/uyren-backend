"""HTTP endpoints for phone sign-in and session tokens."""

from fastapi import APIRouter, Request, status

from app.core.deps import client_ip
from app.core.errors import envelope
from app.modules.identity.deps import AuthDep, OtpDep
from app.modules.identity.schemas import OtpRequestIn, OtpVerifyIn, RefreshIn, SocialIn

router = APIRouter(prefix="/v1/auth", tags=["auth"])


@router.post("/otp/request", status_code=status.HTTP_202_ACCEPTED)
async def request_otp(body: OtpRequestIn, request: Request, auth: AuthDep) -> dict:
    return envelope(await auth.request_otp(body.phone, ip=client_ip(request)))


@router.post("/otp/verify")
async def verify_otp(body: OtpVerifyIn, auth: AuthDep) -> dict:
    return envelope((await auth.verify_otp(body.phone, body.code)).model_dump(mode="json"))


@router.post("/social")
async def social(body: SocialIn, request: Request, auth: AuthDep, otp: OtpDep) -> dict:
    await otp.limit_social(client_ip(request))
    subject = await request.app.state.social_verifier.verify(body.provider, body.id_token, body.nonce)
    return envelope((await auth.social_sign_in(body.provider, subject)).model_dump(mode="json"))


@router.post("/refresh")
async def refresh(body: RefreshIn, auth: AuthDep) -> dict:
    return envelope((await auth.refresh(body.refresh_token)).model_dump(mode="json"))


@router.post("/logout")
async def logout(body: RefreshIn, auth: AuthDep) -> dict:
    await auth.logout(body.refresh_token)
    return envelope(None)
