"""`/v1/me`: composes identity, consent and the profile into the learner's own view."""

from fastapi import APIRouter

from app.core.deps import SessionDep
from app.core.errors import envelope
from app.modules.consent.service import consent_status
from app.modules.identity.deps import CurrentUser
from app.modules.profile.service import profile_view

router = APIRouter(prefix="/v1", tags=["me"])


@router.get("/me")
async def me(user: CurrentUser, session: SessionDep) -> dict:
    consent = await consent_status(session, user.id)
    profile = await profile_view(session, user.id)
    return envelope(
        {"id": str(user.id), "phone": user.phone, "consent": consent.model_dump(), "profile": profile}
    )
