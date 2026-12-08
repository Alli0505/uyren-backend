"""Practice after a report: exercise sets, marked attempts, topic mastery and the learner's word list
(docs/practice-v1.md)."""

import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    ARRAY,
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Index,
    SmallInteger,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base

_USER_FK = "users.id"


class PracticeSet(Base):
    """A handful of exercises served together; results are posted once per set."""

    __tablename__ = "practice_sets"
    __table_args__ = (
        # One warm-up mini-set per learner and Almaty day.
        Index(
            "uq_practice_sets_warmup_day",
            "user_id",
            "day",
            unique=True,
            postgresql_where=text("kind = 'warmup'"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey(_USER_FK, ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(12))  # topic | warmup
    topic_id: Mapped[str] = mapped_column(String(24))
    item_ids: Mapped[list[str]] = mapped_column(ARRAY(String(48)))
    # Each item's payload hash when served: an item changed by the sync before the post is not marked.
    item_hashes: Mapped[list[str] | None] = mapped_column(ARRAY(String(32)))
    day: Mapped[date | None] = mapped_column(Date)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    posted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    summary: Mapped[dict[str, Any] | None] = mapped_column(JSONB)


class PracticeAttempt(Base):
    """One exercise answered, as marked by the server."""

    __tablename__ = "practice_attempts"
    __table_args__ = (
        UniqueConstraint("set_id", "item_id"),
        Index("ix_practice_attempts_user_topic_at", "user_id", "topic_id", "at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    set_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("practice_sets.id", ondelete="CASCADE"))
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey(_USER_FK, ondelete="CASCADE"))
    item_id: Mapped[str] = mapped_column(String(48))
    topic_id: Mapped[str] = mapped_column(String(24))
    correct: Mapped[bool] = mapped_column(Boolean)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class TopicProgress(Base):
    """A learner's mastery of one grammar topic: the last results that count, newest last."""

    __tablename__ = "topic_progress"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey(_USER_FK, ondelete="CASCADE"), primary_key=True)
    topic_id: Mapped[str] = mapped_column(String(24), primary_key=True)
    state: Mapped[str] = mapped_column(String(12))  # practising | mastered
    # [{"ok": bool, "day": "YYYY-MM-DD"}], at most the mastery window.
    recent: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    mastered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class LearnerWord(Base):
    """A tilmate word in the learner's own list, with its spaced review."""

    __tablename__ = "learner_words"
    __table_args__ = (
        UniqueConstraint("user_id", "word_id"),
        Index(
            "ix_learner_words_user_due",
            "user_id",
            "next_review_at",
            postgresql_where=text("known_at IS NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey(_USER_FK, ondelete="CASCADE"))
    word_id: Mapped[str] = mapped_column(String(48))
    source: Mapped[str] = mapped_column(String(12))  # report | get_ready | practice
    seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    known_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    step: Mapped[int] = mapped_column(SmallInteger, default=0, server_default="0")
    next_review_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
