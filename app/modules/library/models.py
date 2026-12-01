"""Local copy of tilmate's practice content: grammar, vocabulary, listening and reading (docs/library-v1.md).

One generic table: each row is one tilmate row as served (`payload`), keyed by its source and id, with the
level and topic pulled out for filtering. tilmate allows 20 requests a second per address, so learners are
served from this copy, never from tilmate directly.
"""

from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, Index, String
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base


class LibraryItem(Base):
    __tablename__ = "library_items"
    __table_args__ = (Index("ix_library_items_source_level_topic", "source", "level", "topic"),)

    source: Mapped[str] = mapped_column(String(24), primary_key=True)
    id: Mapped[str] = mapped_column(String(48), primary_key=True)
    level: Mapped[str | None] = mapped_column(String(2))
    topic: Mapped[str | None] = mapped_column(String(24))
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB)
    payload_hash: Mapped[str] = mapped_column(String(32))
    synced_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    retired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
