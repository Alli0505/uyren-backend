"""Mission runs: one row per mission attempt. A finished run marks the mission done on the path."""

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, SmallInteger, String, select, update
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base


class MissionRun(Base):
    __tablename__ = "mission_runs"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    mission_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("missions.id", ondelete="SET NULL"), index=True
    )
    tilmate_task_id: Mapped[str] = mapped_column(String(24))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    turns: Mapped[int] = mapped_column(SmallInteger, default=0)
    points_covered: Mapped[list[str]] = mapped_column(JSONB, default=list)
    points_total: Mapped[int] = mapped_column(SmallInteger, default=0)


async def record_start(
    session: AsyncSession, user_id: uuid.UUID, mission_id: uuid.UUID | None, task_id: str, now: datetime
) -> uuid.UUID:
    run = MissionRun(user_id=user_id, mission_id=mission_id, tilmate_task_id=task_id, started_at=now)
    session.add(run)
    await session.commit()
    return run.id


async def record_finish(
    session: AsyncSession, run_id: uuid.UUID, turns: int, covered: list[str], total: int, now: datetime
) -> None:
    await session.execute(
        update(MissionRun)
        .where(MissionRun.id == run_id)
        .values(finished_at=now, turns=turns, points_covered=covered, points_total=total)
    )
    await session.commit()


async def finished_task_ids(session: AsyncSession, user_id: uuid.UUID) -> set[str]:
    """Tasks the learner has finished. Keyed by tilmate task, so progress survives new curriculum versions."""
    rows = await session.scalars(
        select(MissionRun.tilmate_task_id)
        .where(MissionRun.user_id == user_id, MissionRun.finished_at.is_not(None))
        .distinct()
    )
    return set(rows)
