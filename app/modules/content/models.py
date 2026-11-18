"""Local mirror of tilmate speaking tasks, so missions never depend on tilmate being up."""

from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, SmallInteger, String
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base


class TilmateTask(Base):
    __tablename__ = "tilmate_tasks"

    id: Mapped[str] = mapped_column(String(24), primary_key=True)
    level: Mapped[str] = mapped_column(String(2), index=True)
    type: Mapped[str] = mapped_column(String(32))
    type_ord: Mapped[int] = mapped_column(SmallInteger)
    theme: Mapped[str] = mapped_column(String(64))
    title: Mapped[str] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(16))
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB)
    source_version: Mapped[str] = mapped_column(String(64))
    synced_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    retired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ContentVersion(Base):
    __tablename__ = "content_versions"

    source: Mapped[str] = mapped_column(String(32), primary_key=True)
    version: Mapped[str] = mapped_column(String(64))
    synced_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
