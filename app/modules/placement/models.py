"""The learner's level, one row per account."""

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base

LEVELS = ("A1", "A2", "B1", "B2", "C1")
PLACEMENT, CHOSEN = "placement", "chosen"


class LearnerLevel(Base):
    __tablename__ = "learner_levels"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    level: Mapped[str] = mapped_column(String(2))
    source: Mapped[str] = mapped_column(String(16))  # placement | chosen
    placement_run_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("mission_runs.id", ondelete="SET NULL")
    )
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
