"""Detours: one optional extra mission per learner when reports show the same weak spot."""

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, String, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base

OPEN, DONE, SKIPPED = "open", "done", "skipped"


class Detour(Base):
    __tablename__ = "detours"
    __table_args__ = (
        # At most one open detour per learner (docs/detours-v1.md).
        Index("uq_detours_one_open", "user_id", unique=True, postgresql_where=text("status = 'open'")),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    tilmate_task_id: Mapped[str] = mapped_column(String(24))
    reason: Mapped[str] = mapped_column(String(16))
    # The graded run that opened it; unique, so grading a run twice never opens a second detour.
    source_run_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("mission_runs.id", ondelete="SET NULL"), unique=True
    )
    status: Mapped[str] = mapped_column(String(8), default=OPEN)
    opened_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    closed_run_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("mission_runs.id", ondelete="SET NULL")
    )
