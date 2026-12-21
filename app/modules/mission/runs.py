"""Mission runs: one row per mission attempt. A finished run marks the mission done on the path."""

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    Select,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
    select,
    update,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.modules.identity.models import User
from app.modules.mission.script import PLACEMENT_TASK_ID


class AccountClosed(Exception):
    """The learner deleted their account: nothing new may be written for them."""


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
    # When the learner's first turn claimed a daily mission slot (docs/billing-v1.md); None = never spoken.
    counted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    turns: Mapped[int] = mapped_column(SmallInteger, default=0)
    points_covered: Mapped[list[str]] = mapped_column(JSONB, default=list)
    points_total: Mapped[int] = mapped_column(SmallInteger, default=0)
    # When the retention job erased what the learner said or wrote (docs/retention-v1.md); None = still here.
    content_erased_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class MissionTurn(Base):
    __tablename__ = "mission_turns"
    __table_args__ = (UniqueConstraint("run_id", "index", name="uq_mission_turns_run_index"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("mission_runs.id", ondelete="CASCADE"), index=True)
    index: Mapped[int] = mapped_column(SmallInteger)
    point_id: Mapped[str | None] = mapped_column(String(8))
    text: Mapped[str] = mapped_column(Text)
    languages: Mapped[dict[str, float]] = mapped_column(JSONB, default=dict)
    rescue: Mapped[bool] = mapped_column(Boolean)
    covered: Mapped[bool] = mapped_column(Boolean)
    audio_key: Mapped[str | None] = mapped_column(String(200))
    # A recorded answer (docs/answers-v1.md) is stored before it is transcribed; the grading job fills `text`.
    needs_transcript: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    # Timed words of a sent answer ({text, start, end, lang, conf}); None for live turns and older answers.
    words: Mapped[list[dict] | None] = mapped_column(JSONB, nullable=True)
    duration_ms: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


@dataclass(frozen=True)
class TurnRecord:
    index: int
    point_id: str | None
    text: str
    languages: dict[str, float]
    rescue: bool
    covered: bool
    duration_ms: int


async def record_turn(
    session: AsyncSession, run_id: uuid.UUID, turn: TurnRecord, audio_key: str | None, now: datetime
) -> None:
    session.add(
        MissionTurn(
            run_id=run_id,
            index=turn.index,
            point_id=turn.point_id,
            text=turn.text,
            languages=turn.languages,
            rescue=turn.rescue,
            covered=turn.covered,
            audio_key=audio_key,
            duration_ms=turn.duration_ms,
            created_at=now,
        )
    )
    await session.commit()


async def _lock_live_learner(session: AsyncSession, owner: Select[Any], exclusive: bool = False) -> None:
    """Holds the learner row (FOR SHARE, or FOR UPDATE if `exclusive`) until the caller commits, so account
    deletion waits for this write and the purge then sees it; a learner already deleted is refused instead."""
    row = (await session.execute(owner.with_for_update(read=not exclusive, of=User))).first()
    if row is None or row.deleted_at is not None:
        raise AccountClosed("the learner's account is deleted")


async def lock_live_learner(session: AsyncSession, user_id: uuid.UUID, exclusive: bool = False) -> None:
    """`exclusive` also serialises this learner's own concurrent writes (e.g. a per-learner cap)."""
    await _lock_live_learner(session, select(User.deleted_at).where(User.id == user_id), exclusive)


async def lock_live_run_owner(session: AsyncSession, run_id: uuid.UUID) -> None:
    """Like `lock_live_learner`, by run. A run that no longer exists (purged) is refused too."""
    await _lock_live_learner(
        session,
        select(User.deleted_at)
        .join(MissionRun, MissionRun.user_id == User.id)
        .where(MissionRun.id == run_id),
    )


async def record_start(
    session: AsyncSession, user_id: uuid.UUID, mission_id: uuid.UUID | None, task_id: str, now: datetime
) -> uuid.UUID:
    await lock_live_learner(session, user_id)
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


async def first_finished_at(session: AsyncSession, user_id: uuid.UUID) -> dict[str, datetime]:
    """Task → when the learner first finished it; a task in here is done (docs/daily-sets-v1.md)."""
    rows = await session.execute(
        select(MissionRun.tilmate_task_id, func.min(MissionRun.finished_at))
        .where(
            MissionRun.user_id == user_id,
            MissionRun.finished_at.is_not(None),
            MissionRun.tilmate_task_id != PLACEMENT_TASK_ID,
        )
        .group_by(MissionRun.tilmate_task_id)
    )
    return {task_id: when for task_id, when in rows.all()}


async def finished_task_ids(session: AsyncSession, user_id: uuid.UUID) -> set[str]:
    """Tasks the learner has finished. Keyed by tilmate task, so progress survives new curriculum versions."""
    rows = await session.scalars(
        select(MissionRun.tilmate_task_id)
        .where(
            MissionRun.user_id == user_id,
            MissionRun.finished_at.is_not(None),
            MissionRun.tilmate_task_id != PLACEMENT_TASK_ID,
        )
        .distinct()
    )
    return set(rows)
