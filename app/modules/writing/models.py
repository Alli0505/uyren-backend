"""A learner's writing attempt: the text as sent, its status and report (docs/writing-v1.md)."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, Float, ForeignKey, Index, Integer, SmallInteger, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base

QUEUED = "queued"
GRADING = "grading"
GRADED = "graded"
TOO_SHORT = "too_short"
OFF_TOPIC = "off_topic"
NOT_ENGLISH = "not_english"
COPIED = "copied"
UNSAFE = "unsafe"
FAILED = "failed"
# Decided in the request, before any AI: never counted against the day.
PRECHECK_STATUSES = (TOO_SHORT, NOT_ENGLISH, COPIED, UNSAFE)


class WritingAttempt(Base):
    __tablename__ = "writing_attempts"
    __table_args__ = (
        Index("ix_writing_attempts_user_counted", "user_id", "counted_at"),
        Index("ix_writing_attempts_user_task_created", "user_id", "task_id", "created_at"),
    )

    # Made by the phone, so a resend after a lost response is recognised.
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    task_id: Mapped[str] = mapped_column(ForeignKey("writing_tasks.id", ondelete="RESTRICT"))
    mission_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("missions.id", ondelete="SET NULL"))
    # Exactly as sent: report spans are UTF-16 positions in it.
    text: Mapped[str] = mapped_column(Text)
    lang: Mapped[str] = mapped_column(String(2))
    pasted_chars: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(16))
    word_count: Mapped[int] = mapped_column(Integer)
    report: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    total: Mapped[float | None] = mapped_column(Float)
    band: Mapped[str | None] = mapped_column(String(8))
    grader: Mapped[str | None] = mapped_column(String(32))
    # Set when the attempt took the day's mission (free) or one of Plus's daily texts.
    counted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    tries: Mapped[int] = mapped_column(SmallInteger, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    graded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # When the retention job erased what the learner said or wrote (docs/retention-v1.md); None = still here.
    content_erased_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
