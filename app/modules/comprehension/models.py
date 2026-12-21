"""A finished listening or reading mission (docs/listening-reading-v1.md)."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, ForeignKey, Index, SmallInteger, String
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base


class ComprehensionRun(Base):
    """One clip or text answered in full, as marked by the server. Keyed by the library item, so a new
    curriculum version keeps the learner's progress."""

    __tablename__ = "comprehension_runs"
    __table_args__ = (Index("ix_comprehension_runs_user_source_at", "user_id", "source", "finished_at"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    source: Mapped[str] = mapped_column(String(12))  # listening | reading
    item_id: Mapped[str] = mapped_column(String(48))
    mission_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("missions.id", ondelete="SET NULL"))
    # {"<q_no>": "<answer>"} as posted.
    answers: Mapped[dict[str, Any]] = mapped_column(JSONB)
    correct: Mapped[int] = mapped_column(SmallInteger)
    total: Mapped[int] = mapped_column(SmallInteger)
    # The item's payload hash when marked.
    item_hash: Mapped[str] = mapped_column(String(64))
    finished_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # When the retention job erased what the learner said or wrote (docs/retention-v1.md); None = still here.
    content_erased_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
