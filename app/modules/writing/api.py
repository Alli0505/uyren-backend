"""Writing missions (docs/writing-v1.md): the task card, sending a text, and its report.

A text stopped by the checks before grading is answered at once and never counted; any other text takes the
day's mission (free) or one of Plus's daily texts, then waits in the queue for the grader."""

import logging
import uuid
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import ClockDep, SessionDep
from app.core.errors import AppError, envelope
from app.core.ratelimit import HOUR_S
from app.modules.answers.service import QuotaUsed
from app.modules.content.writing_models import WritingTask
from app.modules.curriculum.models import WRITING, Mission
from app.modules.identity.deps import CurrentUser, user_limit
from app.modules.mission.runs import AccountClosed
from app.modules.writing.checks import precheck, word_count
from app.modules.writing.models import GRADED, GRADING, QUEUED, WritingAttempt
from app.modules.writing.prompt import DEFAULT_LANG
from app.modules.writing.quota import WritingLimit, claim_attempt
from app.modules.writing.views import attempt_summary, model_text, model_view, task_card

logger = logging.getLogger("uyren.writing")
router = APIRouter(prefix="/v1/writing", tags=["writing"])
_writes = [Depends(user_limit("practice", "practice_writes_per_user_per_hour", HOUR_S))]
MAX_CHARS = 4000
MAX_WORDS_SHARE = 3  # of the task's words_max
RECENT_ATTEMPTS = 20


class AttemptBody(BaseModel):
    attempt_id: uuid.UUID
    text: Annotated[str, Field(min_length=1, max_length=MAX_CHARS)]
    lang: Literal["en", "kk", "ru"] = DEFAULT_LANG  # the report language (the app's interface language)
    pasted_chars: Annotated[int, Field(ge=0, le=MAX_CHARS)] = 0
    mission_id: uuid.UUID | None = None


async def _task(session: AsyncSession, task_id: str) -> WritingTask:
    task = await session.get(WritingTask, task_id[:24])
    if task is None or task.retired_at is not None:
        raise AppError("task_not_found", "Unknown writing task", 404)
    return task


async def _mission_for(
    session: AsyncSession, mission_id: uuid.UUID | None, task: WritingTask
) -> uuid.UUID | None:
    """Kept only when it is a writing mission pointing at this very task."""
    if mission_id is None:
        return None
    return await session.scalar(
        select(Mission.id).where(
            Mission.id == mission_id, Mission.kind == WRITING, Mission.writing_task_id == task.id
        )
    )


async def _attempts(session: AsyncSession, user_id: uuid.UUID, task_id: str) -> list[WritingAttempt]:
    rows = await session.scalars(
        select(WritingAttempt)
        .where(WritingAttempt.user_id == user_id, WritingAttempt.task_id == task_id)
        .order_by(WritingAttempt.created_at.desc())
        .limit(RECENT_ATTEMPTS)
    )
    return list(rows.all())


@router.get("/attempts/{attempt_id}")
async def get_attempt(attempt_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> dict:
    attempt = await session.get(WritingAttempt, attempt_id)
    if attempt is None or attempt.user_id != user.id:
        raise AppError("attempt_not_found", "Unknown writing attempt", 404)
    report = attempt.report
    if report is not None and attempt.status == GRADED:
        report = {**report, "history": await _history(session, attempt)}
    return envelope(
        {
            "attempt_id": str(attempt.id),
            "task_id": attempt.task_id,
            "status": attempt.status,
            "report": report,
        }
    )


async def _history(session: AsyncSession, attempt: WritingAttempt) -> list[float]:
    """Totals of the learner's earlier graded texts on this task, oldest first (tilmate's `history`)."""
    totals = await session.scalars(
        select(WritingAttempt.total)
        .where(
            WritingAttempt.user_id == attempt.user_id,
            WritingAttempt.task_id == attempt.task_id,
            WritingAttempt.status == GRADED,
            WritingAttempt.created_at < attempt.created_at,
        )
        .order_by(WritingAttempt.created_at)
    )
    return [t for t in totals.all() if t is not None]


@router.get("/{task_id}")
async def get_task(task_id: str, user: CurrentUser, session: SessionDep) -> dict:
    task = await _task(session, task_id)
    attempts = await _attempts(session, user.id, task.id)
    graded = any(a.status == GRADED for a in attempts)
    return envelope(
        {
            "task": task_card(task),
            "model": model_view(task) if graded else None,
            "attempts": [attempt_summary(a) for a in attempts],
            "last_text": attempts[0].text if attempts else None,
        }
    )


def _answer(response: Response, attempt: WritingAttempt) -> dict[str, Any]:
    waiting = attempt.status in (QUEUED, GRADING)
    response.status_code = status.HTTP_202_ACCEPTED if waiting else status.HTTP_200_OK
    data: dict[str, Any] = {"attempt_id": str(attempt.id), "status": attempt.status}
    if not waiting:
        data["word_count"] = attempt.word_count
    return envelope(data)


def _resend(existing: WritingAttempt, user_id: uuid.UUID, task_id: str) -> WritingAttempt:
    if existing.user_id != user_id or existing.task_id != task_id:
        raise AppError("attempt_conflict", "This attempt id is already used", 409)
    return existing


@router.post("/{task_id}/attempts", dependencies=_writes)
async def send_attempt(
    task_id: str,
    body: AttemptBody,
    request: Request,
    response: Response,
    user: CurrentUser,
    session: SessionDep,
    clock: ClockDep,
) -> dict:
    task = await _task(session, task_id)
    existing = await session.get(WritingAttempt, body.attempt_id)
    if existing is not None:
        return _answer(response, _resend(existing, user.id, task.id))
    words = word_count(body.text)
    if words > MAX_WORDS_SHARE * int(task.payload.get("words_max") or 0):
        raise AppError("text_too_long", "The text is much longer than the task asks", 422)
    settings, now = request.app.state.settings, clock()
    attempt = WritingAttempt(
        id=body.attempt_id,
        user_id=user.id,
        task_id=task.id,
        mission_id=await _mission_for(session, body.mission_id, task),
        text=body.text,
        lang=body.lang,
        pasted_chars=body.pasted_chars,
        status=QUEUED,
        word_count=words,
        tries=0,
    )
    stopped = precheck(body.text, task.payload, model_text(task), settings.writing_copy_threshold)
    try:
        if stopped is not None:
            attempt.status, attempt.created_at, attempt.updated_at = stopped, now, now
            session.add(attempt)
            await session.commit()
            return _answer(response, attempt)
        stored = await claim_attempt(
            session, attempt, now, settings.free_missions_per_day, settings.plus_writing_per_day
        )
    except QuotaUsed:
        raise AppError("quota_exceeded", "Today's free mission is used", 402) from None
    except WritingLimit:
        raise AppError(
            "writing_limit", "You have sent enough texts for today. Come back tomorrow.", 429
        ) from None
    except AccountClosed:
        raise AppError("token_invalid", "Sign in again.", 401) from None
    except IntegrityError:
        await session.rollback()  # the same id sent twice at once: the first send won
        existing = await session.get(WritingAttempt, body.attempt_id)
        if existing is None:
            raise
        return _answer(response, _resend(existing, user.id, task.id))
    if stored is not attempt:
        return _answer(response, _resend(stored, user.id, task.id))
    await _enqueue(request, attempt.id)
    return _answer(response, attempt)


async def _enqueue(request: Request, attempt_id: uuid.UUID) -> None:
    try:
        await request.app.state.grading_queue.enqueue_writing(attempt_id)
    except Exception:
        logger.warning(
            "Could not enqueue grading for text %s; the sweeper will retry", attempt_id, exc_info=True
        )
