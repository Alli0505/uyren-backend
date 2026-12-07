"""HTTP endpoints for the consent text, acceptance and withdrawal."""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query

from app.core.deps import ClockDep, SessionDep, SettingsDep
from app.core.errors import envelope
from app.core.ratelimit import DAY_S
from app.modules.consent.schemas import AcceptIn, ConsentTextOut, ProcessorOut
from app.modules.consent.service import ConsentService
from app.modules.consent.texts import DEFAULT_LANG, current_text
from app.modules.identity.deps import CurrentUser, user_limit

router = APIRouter(prefix="/v1/consent", tags=["consent"])


def get_consent_service(session: SessionDep, settings: SettingsDep, clock: ClockDep) -> ConsentService:
    return ConsentService(session=session, settings=settings, clock=clock)


ConsentDep = Annotated[ConsentService, Depends(get_consent_service)]
_writes = [Depends(user_limit("consent", "consent_writes_per_user_per_day", DAY_S))]


@router.get("/current")
async def get_current(lang: Annotated[Literal["en", "kk", "ru"], Query()] = DEFAULT_LANG) -> dict:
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
async def accept(body: AcceptIn, user: CurrentUser, consent: ConsentDep) -> dict:
    status = (await consent.accept(user, body.version, body.birth_year, body.guardian_confirmed)).status
    return envelope({"status": status})


@router.post("/withdraw", dependencies=_writes)
async def withdraw(user: CurrentUser, consent: ConsentDep) -> dict:
    return envelope({"status": (await consent.withdraw(user)).status})
