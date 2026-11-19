"""Reading and saving the learner's profile."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import func
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.mission.runs import lock_live_learner
from app.modules.profile.models import LearnerProfile
from app.modules.profile.schemas import ProfileBody

_NO_PROFILE: dict[str, Any] = {
    "display_name": None,
    "avatar": None,
    "bio": "",
    "goals": [],
    "onboarded": False,
}


def _view(row: Any) -> dict[str, Any]:
    return {
        "display_name": row.display_name,
        "avatar": row.avatar,
        "bio": row.bio,
        "goals": list(row.goals),
        "onboarded": row.onboarded_at is not None,
    }


async def profile_view(session: AsyncSession, user_id: uuid.UUID) -> dict[str, Any]:
    row = await session.get(LearnerProfile, user_id)
    return _view(row) if row else {**_NO_PROFILE, "goals": []}


async def save_profile(
    session: AsyncSession, user_id: uuid.UUID, body: ProfileBody, now: datetime
) -> dict[str, Any]:
    """Creates or replaces the profile in one statement and returns its view. The first save is the moment
    of onboarding, kept for good. Raises AccountClosed, writing nothing, once the learner has deleted their
    account."""
    await lock_live_learner(session, user_id)
    values = {
        "display_name": body.display_name,
        "avatar": body.avatar,
        "bio": body.bio,
        "goals": list(body.goals),
        "updated_at": now,
    }
    saved = await session.execute(
        insert(LearnerProfile)
        .values(user_id=user_id, onboarded_at=now, **values)
        .on_conflict_do_update(
            index_elements=[LearnerProfile.user_id],
            set_={**values, "onboarded_at": func.coalesce(LearnerProfile.onboarded_at, now)},
        )
        .returning(
            LearnerProfile.display_name,
            LearnerProfile.avatar,
            LearnerProfile.bio,
            LearnerProfile.goals,
            LearnerProfile.onboarded_at,
        )
    )
    view = _view(saved.one())
    await session.commit()
    return view
