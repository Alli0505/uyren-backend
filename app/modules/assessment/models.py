"""One assessment per finished run, and the learner's mistake bank."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, ForeignKey, Index, SmallInteger, String, Text, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base

QUEUED, RUNNING, DONE, PARTIAL, BLOCKED = "queued", "running", "done", "partial", "blocked"
TERMINAL = frozenset({DONE, PARTIAL, BLOCKED})


class Assessment(Base):
    __tablename__ = "assessments"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("mission_runs.id", ondelete="CASCADE"), unique=True)
    status: Mapped[str] = mapped_column(String(16), default=QUEUED)
    attempts: Mapped[int] = mapped_column(SmallInteger, default=0)
    grader: Mapped[str | None] = mapped_column(String(32))
    report: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    queued_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # Last time the row changed state; the sweeper looks for rows stuck too long since then.
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Mistake(Base):
    __tablename__ = "mistakes"
    __table_args__ = (
        # The warm-up asks for a learner's due, unmastered fixes (docs/detours-v1.md).
        Index(
            "ix_mistakes_user_due",
            "user_id",
            "next_review_at",
            postgresql_where=text("mastered_at IS NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("mission_runs.id", ondelete="CASCADE"))
    turn_index: Mapped[int] = mapped_column(SmallInteger)
    original: Mapped[str] = mapped_column(Text)
    better: Mapped[str] = mapped_column(Text)
    why_kk: Mapped[str] = mapped_column(Text, default="")
    why_ru: Mapped[str] = mapped_column(Text, default="")
    why_en: Mapped[str] = mapped_column(Text, default="", server_default="")  # "" on older fixes
    # The tilmate grammar topic to practise for this fix (docs/answers-v1.md), when the grader named one.
    topic_id: Mapped[str | None] = mapped_column(String(24))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    next_review_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # Warm-up review: 0 = new … 3 = last step; mastered fixes are never due again.
    review_step: Mapped[int] = mapped_column(SmallInteger, default=0, server_default="0")
    last_reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    mastered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
