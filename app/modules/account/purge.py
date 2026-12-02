"""Erases a deleted learner's data: runs (turns, reports, mistakes), audio files, feedback, the invite link,
consents, tokens, the level and the profile,
the Apple/Google link, Plus entitlements and store webhook events, push devices and reminders, and the
phone. Kaspi orders stay as accounting records (no personal data).

Safe to run more than once. The user row stays, without personal data, so ids in logs stay meaningful.
"""

import logging
import uuid
from datetime import datetime

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.assessment.models import Mistake
from app.modules.beta.models import Feedback, InviteUse
from app.modules.billing.models import BillingEvent, Entitlement
from app.modules.comprehension.models import ComprehensionRun
from app.modules.consent.models import Consent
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


async def purge_user(session: AsyncSession, user_id: uuid.UUID, audio: AudioStore, now: datetime) -> None:
    user = await session.get(User, user_id)
    if user is None:
        return
    if user.deleted_at is None:
        raise ValueError(f"user {user_id} is not deleted; refusing to purge")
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
    await session.execute(delete(AuthIdentity).where(AuthIdentity.user_id == user_id))
    await session.execute(delete(Entitlement).where(Entitlement.user_id == user_id))
    await session.execute(delete(BillingEvent).where(BillingEvent.user_id == user_id))
    await session.execute(delete(PushDevice).where(PushDevice.user_id == user_id))
    await session.execute(delete(ReminderSetting).where(ReminderSetting.user_id == user_id))
    await session.execute(delete(ReminderSent).where(ReminderSent.user_id == user_id))
    user.phone = None
    user.purged_at = user.purged_at or now
    await session.commit()
    logger.info("Purged user %s: %d runs", user_id, len(run_ids))
