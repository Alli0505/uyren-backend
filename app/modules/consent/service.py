"""Accepting and withdrawing consent to voice recording.

Age is self-declared as a birth year, so both age lines are drawn conservatively:
anyone who may be under 13 is refused, anyone who may be under 18 needs a parent or guardian to confirm
on the learner's device, and the birth year cannot be changed once given.
"""

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import Clock
from app.core.config import Settings
from app.core.errors import AppError
from app.modules.consent.models import GRANTED, NONE, WITHDRAWN, Consent
from app.modules.consent.schemas import ConsentStatusOut
from app.modules.consent.texts import current_text
from app.modules.identity.models import User

MIN_AGE = 13


async def latest_consent(session: AsyncSession, user_id: uuid.UUID) -> Consent | None:
    return await session.scalar(
        select(Consent).where(Consent.user_id == user_id).order_by(Consent.seq.desc()).limit(1)
    )


async def consent_status(session: AsyncSession, user_id: uuid.UUID) -> ConsentStatusOut:
    consent = await latest_consent(session, user_id)
    # Anything else is a row left waiting for a parent's SMS code (removed): the learner accepts again.
    if consent is None or consent.status not in (GRANTED, WITHDRAWN):
        return ConsentStatusOut(status=NONE)
    return ConsentStatusOut(status=consent.status, version=consent.version)


class ConsentService:
    def __init__(self, session: AsyncSession, settings: Settings, clock: Clock) -> None:
        self._session = session
        self._settings = settings
        self._clock = clock

    async def accept(
        self, user: User, version: str, birth_year: int, guardian_confirmed: bool
    ) -> ConsentStatusOut:
        """Consent is granted at once. `guardian_confirmed`: a parent or guardian ticked the box on the
        learner's device; required for anyone who may be under 18."""
        if version != current_text().version:
            raise AppError("consent_version_mismatch", "The consent text has changed. Read it again.", 409)
        latest = await latest_consent(self._session, user.id)
        self._check_can_accept(latest, birth_year)
        if latest is not None and latest.status == GRANTED and latest.version == version:
            return ConsentStatusOut(status=GRANTED)  # already given for this text: a retry adds no row
        now = self._clock()
        is_minor = now.year - birth_year <= self._settings.adult_age
        if is_minor and not guardian_confirmed:
            raise AppError(
                "guardian_required", "Learners under 18 need a parent or guardian to confirm.", 422
            )
        self._session.add(
            Consent(
                user_id=user.id,
                version=version,
                birth_year=birth_year,
                accepted_at=now,
                status=GRANTED,
                guardian_verified_at=now if is_minor else None,
            )
        )
        await self._session.commit()
        return ConsentStatusOut(status=GRANTED)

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
        if latest is not None and latest.birth_year != birth_year:
            raise AppError("birth_year_locked", "Your birth year cannot be changed. Contact support.", 409)
        if self._clock().year - birth_year <= MIN_AGE:
            raise AppError("age_not_allowed", f"Uyren is for learners born {MIN_AGE + 1}+ years ago.", 422)
