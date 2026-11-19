"""Accepting, confirming (by a parent) and withdrawing consent to voice recording.

Age is self-declared as a birth year, so both age lines are drawn conservatively:
anyone who may be under 13 is refused, anyone who may be under 18 needs a parent's SMS code,
and the birth year cannot be changed once given.
"""

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import Clock
from app.core.config import Settings
from app.core.errors import AppError
from app.modules.consent.models import GRANTED, NONE, PENDING_GUARDIAN, WITHDRAWN, Consent
from app.modules.consent.schemas import ConsentStatusOut
from app.modules.consent.texts import current_text
from app.modules.identity.models import User
from app.modules.identity.otp import OtpService
from app.modules.identity.phone import normalize_phone

MIN_AGE = 13


async def latest_consent(session: AsyncSession, user_id: uuid.UUID) -> Consent | None:
    return await session.scalar(
        select(Consent).where(Consent.user_id == user_id).order_by(Consent.seq.desc()).limit(1)
    )


async def consent_status(session: AsyncSession, user_id: uuid.UUID) -> ConsentStatusOut:
    consent = await latest_consent(session, user_id)
    if consent is None:
        return ConsentStatusOut(status=NONE)
    return ConsentStatusOut(status=consent.status, version=consent.version)


def guardian_purpose(user_id: uuid.UUID) -> str:
    return f"guardian:{user_id}"


class ConsentService:
    def __init__(self, session: AsyncSession, settings: Settings, otp: OtpService, clock: Clock) -> None:
        self._session = session
        self._settings = settings
        self._otp = otp
        self._clock = clock

    async def accept(
        self, user: User, version: str, birth_year: int, guardian_phone: str | None, ip: str
    ) -> dict[str, str | int]:
        """Returns `{status}`, plus the parent-code timers when a code was sent."""
        if version != current_text().version:
            raise AppError("consent_version_mismatch", "The consent text has changed. Read it again.", 409)
        latest = await latest_consent(self._session, user.id)
        self._check_can_accept(latest, birth_year)
        if latest is not None and latest.status == GRANTED and latest.version == version:
            return {"status": GRANTED}  # already given for this text: a retry adds no row
        is_minor = self._clock().year - birth_year <= self._settings.adult_age
        consent = Consent(
            user_id=user.id,
            version=version,
            birth_year=birth_year,
            accepted_at=self._clock(),
            status=PENDING_GUARDIAN if is_minor else GRANTED,
            guardian_phone=self._guardian_phone(guardian_phone, user.phone) if is_minor else None,
        )
        self._session.add(consent)
        await self._session.commit()
        if consent.guardian_phone is None:
            return {"status": consent.status}
        # Sent after the commit: if the SMS fails, the pending row stays and /guardian/resend recovers it.
        timers = await self._otp.request(consent.guardian_phone, purpose=guardian_purpose(user.id), ip=ip)
        return {"status": consent.status, **timers}

    async def verify_guardian(self, user: User, code: str, ip: str = "unknown") -> ConsentStatusOut:
        consent, guardian_phone = await self._pending(user.id)
        await self._otp.verify(guardian_phone, code, purpose=guardian_purpose(user.id), ip=ip)
        consent.status = GRANTED
        consent.guardian_verified_at = self._clock()
        await self._session.commit()
        return ConsentStatusOut(status=GRANTED)

    async def resend_guardian(self, user: User, ip: str) -> dict[str, int]:
        _, guardian_phone = await self._pending(user.id)
        return await self._otp.request(guardian_phone, purpose=guardian_purpose(user.id), ip=ip)

    async def withdraw(self, user: User) -> ConsentStatusOut:
        latest = await latest_consent(self._session, user.id)
        if latest is None or latest.status == WITHDRAWN:
            raise AppError("not_found", "There is no consent to withdraw.", 404)
        self._session.add(
            Consent(
                user_id=user.id,
                version=latest.version,
                birth_year=latest.birth_year,
                accepted_at=self._clock(),
                status=WITHDRAWN,
            )
        )
        await self._session.commit()
        return ConsentStatusOut(status=WITHDRAWN)

    def _check_can_accept(self, latest: Consent | None, birth_year: int) -> None:
        if latest is not None and latest.status == PENDING_GUARDIAN:
            raise AppError("guardian_pending", "Your parent has not confirmed yet.", 409)
        if latest is not None and latest.birth_year != birth_year:
            raise AppError("birth_year_locked", "Your birth year cannot be changed. Contact support.", 409)
        if self._clock().year - birth_year <= MIN_AGE:
            raise AppError("age_not_allowed", f"Uyren is for learners born {MIN_AGE + 1}+ years ago.", 422)

    def _guardian_phone(self, raw: str | None, learner_phone: str | None) -> str:
        if not raw:
            raise AppError("guardian_required", "Learners under 18 need a parent's phone number.", 422)
        phone = normalize_phone(raw, self._settings.allowed_phone_regions)
        if phone == learner_phone:
            raise AppError("guardian_same_phone", "Enter your parent's number, not your own.", 422)
        return phone

    async def _pending(self, user_id: uuid.UUID) -> tuple[Consent, str]:
        consent = await latest_consent(self._session, user_id)
        if consent is None or consent.status != PENDING_GUARDIAN or consent.guardian_phone is None:
            raise AppError("guardian_not_pending", "There is no parent confirmation waiting.", 409)
        return consent, consent.guardian_phone
