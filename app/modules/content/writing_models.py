"""Local mirror of tilmate writing tasks, their model answers and the rubric (docs/writing-v1.md)."""

from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, SmallInteger, String
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base


class WritingTask(Base):
    __tablename__ = "writing_tasks"

    id: Mapped[str] = mapped_column(String(24), primary_key=True)
    level: Mapped[str] = mapped_column(String(2), index=True)
    type: Mapped[str] = mapped_column(String(32))
    type_ord: Mapped[int] = mapped_column(SmallInteger)
    title: Mapped[str] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(16))
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB)
    # The `writing_models` row: shown to a learner only after their first graded attempt.
    model: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    source_version: Mapped[str] = mapped_column(String(64))
    synced_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    retired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class WritingReference(Base):
    """tilmate's criteria, rubric and bands for the current writing version (one row, id `writing`)."""

    __tablename__ = "writing_reference"

    id: Mapped[str] = mapped_column(String(16), primary_key=True)
    version: Mapped[str] = mapped_column(String(64))
    criteria: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    rubric: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    bands: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    synced_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
