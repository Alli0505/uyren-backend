"""Grades one writing attempt in the worker (docs/writing-v1.md): the grader's judgements become tilmate's
report; corrections with a grammar topic move that topic's mastery back, as a speaking report does."""

import logging
import uuid
from datetime import datetime, timedelta

from sqlalchemy import or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.content.writing_models import WritingReference, WritingTask
from app.modules.content.writing_sync import REFERENCE_ID
from app.modules.identity.models import User
from app.modules.library.repository import grammar_topics_upto
from app.modules.mission.runs import AccountClosed, lock_live_learner
from app.modules.practice.mastery import knock_back
from app.modules.writing.models import FAILED, GRADED, GRADING, OFF_TOPIC, QUEUED, UNSAFE, WritingAttempt
from app.modules.writing.ports import WritingGradeInput, WritingGrader, WritingGradingFailed
from app.modules.writing.report import build_report, sentence_count

logger = logging.getLogger("uyren.writing")
SKIPPED = "skipped"
STUCK_QUEUED_AFTER = timedelta(minutes=2)
# The worker's job timeout (600 s) and a minute's grace.
STUCK_GRADING_AFTER = timedelta(seconds=660)


async def _claim_for_grading(
    session: AsyncSession, attempt_id: uuid.UUID, now: datetime
) -> WritingAttempt | None:
    row = (
        await session.execute(
            select(WritingAttempt, User.deleted_at)
            .join(User, User.id == WritingAttempt.user_id)
            .where(WritingAttempt.id == attempt_id)
            .with_for_update(of=WritingAttempt)
        )
    ).first()
    if row is None:
        return None
    attempt, deleted_at = row
    # Only a queued attempt: one another job is grading right now is left to it (a failed try goes
    # back to `queued`, and the sweeper re-queues a job that died).
    if deleted_at is not None or attempt.status != QUEUED:
        await session.rollback()
        return None
    attempt.status, attempt.tries, attempt.updated_at = GRADING, attempt.tries + 1, now
    await session.commit()
    return attempt


async def grade_attempt(
    session: AsyncSession, attempt_id: uuid.UUID, grader: WritingGrader, now: datetime
) -> str:
    """The attempt's new status, or `skipped` (already final, gone, or the learner deleted their account).
    A grader failure propagates so the job can retry."""
    attempt = await _claim_for_grading(session, attempt_id, now)
    if attempt is None:
        return SKIPPED
    task = await session.get(WritingTask, attempt.task_id)
    ref = await session.get(WritingReference, REFERENCE_ID)
    if task is None or ref is None:
        raise RuntimeError(f"writing content missing for attempt {attempt_id}")
    topics = await grammar_topics_upto(session, task.level)
    data = WritingGradeInput(
        text=attempt.text,
        task=task.payload,
        level=task.level,
        rubric_d=[r for r in ref.rubric if r.get("kind") == "D"],
        topics=topics,
        lang=attempt.lang,
    )
    result = await grader.grade(data)
    if not result.sentences and sentence_count(attempt.text):
        raise WritingGradingFailed("the grader judged no sentences of a text that has some")
    try:
        # A deleted learner gets nothing written (the purge may be running now).
        await lock_live_learner(session, attempt.user_id)
    except AccountClosed:
        await session.rollback()
        return SKIPPED
    attempt.grader, attempt.updated_at, attempt.graded_at = grader.name, now, now
    if result.unsafe or result.off_topic:
        attempt.status = UNSAFE if result.unsafe else OFF_TOPIC
        attempt.report = {"status": attempt.status, "task_id": task.id}
        await session.commit()
        return attempt.status
    report = build_report(
        attempt.text, task, ref, result, attempt.lang, grader.name, {t.id: t for t in topics}
    )
    attempt.status, attempt.report = GRADED, report
    attempt.total, attempt.band = report["total"], report["band"]
    await _knock_back(session, attempt, report, now)
    await session.commit()
    return GRADED


async def _knock_back(session: AsyncSession, attempt: WritingAttempt, report: dict, now: datetime) -> None:
    """Practice follows the report (docs/practice-v1.md); trouble here never costs the learner a report."""
    try:
        async with session.begin_nested():
            topic_ids = {c["topic_id"] for c in report["corrections"] if c.get("topic_id")}
            await knock_back(session, attempt.user_id, topic_ids, now)
    except Exception:
        logger.exception("Practice update failed for writing attempt %s; the report is kept", attempt.id)


async def requeue(session: AsyncSession, attempt_id: uuid.UUID, now: datetime) -> None:
    """A try that failed: back to the queue for the job's next try."""
    await session.execute(
        update(WritingAttempt)
        .where(WritingAttempt.id == attempt_id, WritingAttempt.status == GRADING)
        .values(status=QUEUED, updated_at=now)
    )
    await session.commit()


async def mark_failed(session: AsyncSession, attempt_id: uuid.UUID, now: datetime) -> None:
    """After the last retry: the attempt gives the day's mission back, so the learner may send again."""
    await session.execute(
        update(WritingAttempt)
        .where(WritingAttempt.id == attempt_id, WritingAttempt.status.in_((QUEUED, GRADING)))
        .values(status=FAILED, counted_at=None, updated_at=now)
    )
    await session.commit()


async def stuck_attempts(session: AsyncSession, now: datetime, limit: int) -> list[WritingAttempt]:
    """Attempts never picked up (the enqueue failed) or whose job died, of learners still here."""
    rows = await session.scalars(
        select(WritingAttempt)
        .join(User, User.id == WritingAttempt.user_id)
        .where(
            User.deleted_at.is_(None),
            or_(
                (WritingAttempt.status == QUEUED) & (WritingAttempt.updated_at < now - STUCK_QUEUED_AFTER),
                (WritingAttempt.status == GRADING) & (WritingAttempt.updated_at < now - STUCK_GRADING_AFTER),
            ),
        )
        .order_by(WritingAttempt.updated_at)
        .limit(limit)
    )
    return list(rows.all())
