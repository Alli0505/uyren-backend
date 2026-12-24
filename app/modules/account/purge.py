"""Erases a deleted learner's data: runs (turns, reports, mistakes), audio files, feedback, the invite link,
consents, tokens, the level and the profile,
the Apple/Google link, Plus entitlements and store webhook events, push devices and reminders. Kaspi orders
stay as accounting records (no personal data).

Our access to the learner's Apple account is ended first (App Store rule 5.1.1(v)). While Apple cannot be
reached, everything else is erased and only the Apple link waits: the user stays unpurged, so the sweeper
tries again, for at most `APPLE_RETRY_FOR`.

Safe to run more than once. The user row stays, without personal data, so ids in logs stay meaningful.
"""

import logging
import uuid
from datetime import datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.assessment.models import Mistake
from app.modules.beta.models import Feedback, InviteUse
from app.modules.billing.models import BillingEvent, Entitlement
from app.modules.comprehension.models import ComprehensionRun
from app.modules.consent.models import Consent
from app.modules.identity.apple_tokens import AppleTokens
from app.modules.identity.models import AuthIdentity, RefreshToken, User
from app.modules.mission.runs import MissionRun
from app.modules.placement.models import LearnerLevel
from app.modules.practice.models import LearnerWord, PracticeSet, TopicProgress
from app.modules.profile.models import LearnerProfile
from app.modules.reminders.models import PushDevice, ReminderSent, ReminderSetting
from app.modules.review.models import Detour
from app.modules.speech.audio_store import AudioStore
from app.modules.writing.models import WritingAttempt

logger = logging.getLogger("uyren.account")
# Well inside the 30 days in which we promise to erase everything (the privacy policy).
APPLE_RETRY_FOR = timedelta(days=7)


async def _apple_access_ended(session: AsyncSession, user_id: uuid.UUID, apple: AppleTokens | None) -> bool:
    tokens = await session.scalars(
        select(AuthIdentity.apple_token).where(
            AuthIdentity.user_id == user_id, AuthIdentity.apple_token.is_not(None)
        )
    )
    # A list, so one failure does not stop the others.
    return all([apple is not None and await apple.revoke(token) for token in tokens.all() if token])


async def purge_user(
    session: AsyncSession,
    user_id: uuid.UUID,
    audio: AudioStore,
    now: datetime,
    apple: AppleTokens | None = None,
) -> None:
    user = await session.get(User, user_id)
    if user is None:
        return
    if user.deleted_at is None:
        raise ValueError(f"user {user_id} is not deleted; refusing to purge")
    apple_ended = await _apple_access_ended(session, user_id, apple)
    if not apple_ended and now - user.deleted_at >= APPLE_RETRY_FOR:
        logger.error("Gave up ending the Apple access of user %s; erasing the link", user_id)
        apple_ended = True
    run_ids = list((await session.scalars(select(MissionRun.id).where(MissionRun.user_id == user_id))).all())
    for run_id in run_ids:
        await audio.delete_run(run_id)
    await session.execute(delete(Mistake).where(Mistake.user_id == user_id))
    # Practice (docs/practice-v1.md): attempts go with their sets.
    await session.execute(delete(PracticeSet).where(PracticeSet.user_id == user_id))
    await session.execute(delete(TopicProgress).where(TopicProgress.user_id == user_id))
    await session.execute(delete(LearnerWord).where(LearnerWord.user_id == user_id))
    await session.execute(delete(ComprehensionRun).where(ComprehensionRun.user_id == user_id))
    await session.execute(delete(WritingAttempt).where(WritingAttempt.user_id == user_id))
    await session.execute(delete(Feedback).where(Feedback.user_id == user_id))
    await session.execute(delete(InviteUse).where(InviteUse.user_id == user_id))
    await session.execute(delete(Detour).where(Detour.user_id == user_id))
    await session.execute(delete(LearnerLevel).where(LearnerLevel.user_id == user_id))
    await session.execute(delete(LearnerProfile).where(LearnerProfile.user_id == user_id))
    await session.execute(
        delete(MissionRun).where(MissionRun.user_id == user_id)
    )  # cascades turns and reports
    await session.execute(delete(Consent).where(Consent.user_id == user_id))
    await session.execute(delete(RefreshToken).where(RefreshToken.user_id == user_id))
    if apple_ended:
        await session.execute(delete(AuthIdentity).where(AuthIdentity.user_id == user_id))
    await session.execute(delete(Entitlement).where(Entitlement.user_id == user_id))
    await session.execute(delete(BillingEvent).where(BillingEvent.user_id == user_id))
    await session.execute(delete(PushDevice).where(PushDevice.user_id == user_id))
    await session.execute(delete(ReminderSetting).where(ReminderSetting.user_id == user_id))
    await session.execute(delete(ReminderSent).where(ReminderSent.user_id == user_id))
    if apple_ended:
        user.purged_at = user.purged_at or now
    await session.commit()
    if not apple_ended:
        logger.warning("Erased user %s except the Apple link, which waits for Apple", user_id)
        return
    logger.info("Purged user %s: %d runs", user_id, len(run_ids))
