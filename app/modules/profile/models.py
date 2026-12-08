"""The learner's profile (name, avatar, bio, goals), one row per account, written by onboarding."""

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base

NAME_MAX, AVATAR_MAX, BIO_MAX = 40, 32, 160


class LearnerProfile(Base):
    __tablename__ = "learner_profiles"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    display_name: Mapped[str] = mapped_column(String(NAME_MAX))
    # An id the app chose from its own set of pictures; None = no avatar chosen.
    avatar: Mapped[str | None] = mapped_column(String(AVATAR_MAX))
    bio: Mapped[str] = mapped_column(String(BIO_MAX), server_default=text("''"))
    goals: Mapped[list[str]] = mapped_column(JSONB)
    onboarded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # set once, never cleared
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
