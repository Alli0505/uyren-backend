"""Erases learner content older than the promised retention period (docs/retention-v1.md).

Erased: recordings, transcripts, texts, saved mistakes, listening and reading answers, feedback messages and
every word of the reports. Kept until the account is deleted: dates, scores and what progress is made of.

Safe to run again at any time. Each row is its own transaction and is marked (`content_erased_at`) only once
its files are gone, so a failure or a stop halfway leaves the row to be found by the next run.
"""

import logging
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import ColumnElement, delete, select, tuple_, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.modules.assessment.models import Assessment, Mistake
from app.modules.beta.models import Feedback
from app.modules.comprehension.models import ComprehensionRun
from app.modules.mission.runs import MissionRun, MissionTurn
from app.modules.retention.scores import speaking_scores, writing_scores
from app.modules.speech.audio_store import AudioStore
from app.modules.writing.models import WritingAttempt

logger = logging.getLogger("uyren.retention")
BATCH_SIZE = 200

Sessionmaker = async_sessionmaker[AsyncSession]
EraseOne = Callable[[uuid.UUID], Awaitable[None]]


@dataclass(frozen=True)
class Erased:
    """How many of each kind were erased, and how many failed (logged; the next run tries them again)."""

    erased: dict[str, int] = field(default_factory=dict)
    failed: int = 0

    @property
    def total_erased(self) -> int:
        return sum(self.erased.values())

    def plus(self, kind: str, erased: int, failed: int) -> "Erased":
        return Erased({**self.erased, kind: self.erased.get(kind, 0) + erased}, self.failed + failed)


async def _erase_run(session: AsyncSession, run_id: uuid.UUID, now: datetime) -> None:
    await session.execute(delete(Mistake).where(Mistake.run_id == run_id))
    await session.execute(
        update(MissionTurn)
        .where(MissionTurn.run_id == run_id)
        .values(text="", languages={}, words=None, audio_key=None, needs_transcript=False)
    )
    assessment = await session.scalar(select(Assessment).where(Assessment.run_id == run_id).with_for_update())
    if assessment is not None and assessment.report is not None:
        assessment.report = speaking_scores(assessment.report)
    await session.execute(update(MissionRun).where(MissionRun.id == run_id).values(content_erased_at=now))


async def _erase_text(session: AsyncSession, attempt_id: uuid.UUID, now: datetime) -> None:
    attempt = await session.get(WritingAttempt, attempt_id, with_for_update=True)
    if attempt is None:  # the account was purged meanwhile
        return
    attempt.text = ""
    if attempt.report is not None:
        attempt.report = writing_scores(attempt.report)
    attempt.content_erased_at = now


async def _erase_answers(session: AsyncSession, run_id: uuid.UUID, now: datetime) -> None:
    await session.execute(
        update(ComprehensionRun)
        .where(ComprehensionRun.id == run_id)
        .values(answers={}, content_erased_at=now)
    )


async def _erase_feedback(session: AsyncSession, feedback_id: uuid.UUID, now: datetime) -> None:
    await session.execute(delete(Feedback).where(Feedback.id == feedback_id))


async def _each(kind: str, ids: list[uuid.UUID], erase_one: EraseOne) -> tuple[int, int]:
    """(erased, failed). One that fails never stops the others."""
    failed = 0
    for row_id in ids:
        try:
            await erase_one(row_id)
        except Exception:
            failed += 1
            logger.exception("Could not erase expired %s %s", kind, row_id)
    return len(ids) - failed, failed


async def _expired_pages(
    sessionmaker: Sessionmaker, model: Any, at: Any, cutoff: datetime, *pending: ColumnElement[bool]
) -> Any:
    """Ids older than `cutoff`, oldest first, a batch at a time. Each row is seen once, erased or not, so rows
    that keep failing cannot hold the loop."""
    after: tuple[datetime, uuid.UUID] | None = None
    while True:
        query = select(at, model.id).where(at < cutoff, *pending).order_by(at, model.id).limit(BATCH_SIZE)
        if after is not None:
            query = query.where(tuple_(at, model.id) > after)
        async with sessionmaker() as session:
            page = (await session.execute(query)).all()
        if not page:
            return
        yield [row_id for _, row_id in page]
        after = (page[-1][0], page[-1][1])


async def erase_expired(
    sessionmaker: Sessionmaker, audio: AudioStore, now: datetime, retention_days: int
) -> Erased:
    """Erases everything older than `retention_days`. Failures are counted and logged, by id only."""
    cutoff = now - timedelta(days=retention_days)
    result = Erased()

    def in_transaction(erase: Callable[[AsyncSession, uuid.UUID, datetime], Awaitable[None]]) -> EraseOne:
        async def one(row_id: uuid.UUID) -> None:
            async with sessionmaker() as session:
                await erase(session, row_id, now)
                await session.commit()

        return one

    async def run_with_audio(run_id: uuid.UUID) -> None:
        # Files first: if they cannot be deleted, the row stays unmarked and is found again.
        await audio.delete_run(run_id)
        await in_transaction(_erase_run)(run_id)

    kinds: tuple[tuple[str, Any, Any, tuple[ColumnElement[bool], ...], EraseOne], ...] = (
        (
            "runs",
            MissionRun,
            MissionRun.started_at,
            (MissionRun.content_erased_at.is_(None),),
            run_with_audio,
        ),
        (
            "texts",
            WritingAttempt,
            WritingAttempt.created_at,
            (WritingAttempt.content_erased_at.is_(None),),
            in_transaction(_erase_text),
        ),
        (
            "answers",
            ComprehensionRun,
            ComprehensionRun.finished_at,
            (ComprehensionRun.content_erased_at.is_(None),),
            in_transaction(_erase_answers),
        ),
        ("feedback", Feedback, Feedback.created_at, (), in_transaction(_erase_feedback)),
    )
    for kind, model, at, pending, erase_one in kinds:
        result = result.plus(kind, 0, 0)
        async for ids in _expired_pages(sessionmaker, model, at, cutoff, *pending):
            result = result.plus(kind, *await _each(kind, ids, erase_one))
    # Recordings no row led to: a save whose run was never written, or files that came back with a volume.
    left_over = await audio.runs_saved_before(cutoff)
    return result.plus("orphan_recordings", *await _each("orphan_recordings", left_over, audio.delete_run))
