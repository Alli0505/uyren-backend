"""The learner's level, one row per account."""

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base

LEVELS = ("A1", "A2", "B1", "B2", "C1")
# How the level was last set: the level check, the first choice in onboarding, or finishing every mission of
# the level below (docs/placement-v1.md, "How a level changes").
PLACEMENT, CHOSEN, PATH_COMPLETED = "placement", "chosen", "path_completed"


class LearnerLevel(Base):
    __tablename__ = "learner_levels"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    level: Mapped[str] = mapped_column(String(2))
    source: Mapped[str] = mapped_column(String(16))  # placement | chosen | path_completed
    placement_run_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("mission_runs.id", ondelete="SET NULL")
    )
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
