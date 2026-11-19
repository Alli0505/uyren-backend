"""HTTP endpoints for the consent text, acceptance, parent confirmation and withdrawal."""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request

from app.core.deps import ClockDep, SessionDep, SettingsDep, client_ip
from app.core.errors import envelope
from app.core.ratelimit import DAY_S, HOUR_S
from app.modules.consent.schemas import AcceptIn, ConsentTextOut, GuardianVerifyIn, ProcessorOut
from app.modules.consent.service import ConsentService
from app.modules.consent.texts import current_text
from app.modules.identity.deps import CurrentUser, OtpDep, user_limit

router = APIRouter(prefix="/v1/consent", tags=["consent"])


def get_consent_service(
    session: SessionDep, settings: SettingsDep, otp: OtpDep, clock: ClockDep
) -> ConsentService:
    return ConsentService(session=session, settings=settings, otp=otp, clock=clock)


ConsentDep = Annotated[ConsentService, Depends(get_consent_service)]
_writes = [Depends(user_limit("consent", "consent_writes_per_user_per_day", DAY_S))]
_guardian = [Depends(user_limit("guardian", "guardian_per_user_per_hour", HOUR_S))]


@router.get("/current")
async def get_current(lang: Annotated[Literal["kk", "ru"], Query()] = "kk") -> dict:
    text = current_text()
    out = ConsentTextOut(
        version=text.version,
        lang=lang,
        title=text.title[lang],
        body_md=text.body_md[lang],
        processors=[
            ProcessorOut(name=p.name, purpose=p.purpose[lang], country=p.country) for p in text.processors
        ],
    )
    return envelope(out.model_dump())


@router.post("/accept", dependencies=_writes)
async def accept(body: AcceptIn, request: Request, user: CurrentUser, consent: ConsentDep) -> dict:
    return envelope(
        await consent.accept(user, body.version, body.birth_year, body.guardian_phone, ip=client_ip(request))
    )


@router.post("/guardian/verify", dependencies=_guardian)
async def verify_guardian(
    body: GuardianVerifyIn, request: Request, user: CurrentUser, consent: ConsentDep
) -> dict:
    status = (await consent.verify_guardian(user, body.code, ip=client_ip(request))).status
    return envelope({"status": status})


@router.post("/guardian/resend", dependencies=_guardian)
async def resend_guardian(request: Request, user: CurrentUser, consent: ConsentDep) -> dict:
    return envelope(await consent.resend_guardian(user, ip=client_ip(request)))


@router.post("/withdraw", dependencies=_writes)
async def withdraw(user: CurrentUser, consent: ConsentDep) -> dict:
    return envelope({"status": (await consent.withdraw(user)).status})
