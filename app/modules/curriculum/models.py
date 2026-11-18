"""Uyren's own curriculum layer: versions, units and missions that point at tilmate task ids."""

import uuid
from datetime import datetime

from sqlalchemy import (
    DateTime,
    ForeignKey,
    Identity,
    Index,
    Integer,
    SmallInteger,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, Timestamped

DRAFT, PUBLISHED, ARCHIVED = "draft", "published", "archived"


class CurriculumVersion(Timestamped, Base):
    __tablename__ = "curriculum_versions"
    # At most one published version, enforced by the database.
    __table_args__ = (
        Index(
            "uq_curriculum_versions_one_published",
            "status",
            unique=True,
            postgresql_where=text("status = 'published'"),
        ),
    )

    id: Mapped[int] = mapped_column(Integer, Identity(always=True), primary_key=True)
    label: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(16), default=DRAFT)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Unit(Base):
    __tablename__ = "units"
    __table_args__ = (
        UniqueConstraint("version_id", "level", "position", name="uq_units_version_level_position"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    version_id: Mapped[int] = mapped_column(
        ForeignKey("curriculum_versions.id", ondelete="CASCADE"), index=True
    )
    level: Mapped[str] = mapped_column(String(2))
    position: Mapped[int] = mapped_column(SmallInteger)
    theme: Mapped[str] = mapped_column(String(64))
    title_kk: Mapped[str] = mapped_column(String(120))
    title_ru: Mapped[str] = mapped_column(String(120))
    can_do_kk: Mapped[str] = mapped_column(String(200))
    can_do_ru: Mapped[str] = mapped_column(String(200))


class Mission(Base):
    __tablename__ = "missions"
    __table_args__ = (UniqueConstraint("unit_id", "position", name="uq_missions_unit_position"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    unit_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("units.id", ondelete="CASCADE"), index=True)
    position: Mapped[int] = mapped_column(SmallInteger)
    kind: Mapped[str] = mapped_column(String(16))
    # Tasks are soft-retired, never deleted, so RESTRICT keeps every mission pointing at a real task.
    tilmate_task_id: Mapped[str] = mapped_column(
        ForeignKey("tilmate_tasks.id", ondelete="RESTRICT"), index=True
    )
