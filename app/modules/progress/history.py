"""Every finished mission of a learner, whatever its skill (`GET /v1/history`), newest first.

Speaking runs, listening and reading results and written texts live in three tables; this merges them into
one list. Scores are out of 10 for all four skills, as on the Set complete screen: speaking reports graded
before 8 Dec 2026 (out of 6) and writing (out of WRITING_MAX_TOTAL) are brought to 10, and a clip or text
scores its share of right answers. `/v1/runs` stays as it was for older apps.
"""

import base64
import binascii
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import Select, and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import QueryableAttribute
from sqlalchemy.sql.elements import ColumnElement

from app.core.errors import AppError
from app.modules.assessment.models import BLOCKED, DONE, PARTIAL, Assessment
from app.modules.assessment.report import LEGACY_MAX_TOTAL
from app.modules.comprehension.models import ComprehensionRun
from app.modules.comprehension.runs import result_view
from app.modules.content.models import TilmateTask
from app.modules.content.writing_models import WritingTask
from app.modules.library.models import LibraryItem
from app.modules.mission.runs import MissionRun
from app.modules.mission.script import PLACEMENT_TASK_ID
from app.modules.writing.models import GRADED, GRADING, QUEUED, WritingAttempt
from app.modules.writing.report import MAX_TOTAL as WRITING_MAX_TOTAL

SCALE = 10.0

# What a list row says about its score.
STATUS_DONE, STATUS_GRADING, STATUS_PARTIAL, STATUS_NO_SCORE = "done", "grading", "partial", "no_score"


@dataclass(frozen=True)
class Cursor:
    """Where a page ends: the last row's time and id. Sent as URL-safe base64 so `+00:00` survives a query."""

    at: datetime
    id: uuid.UUID

    def encode(self) -> str:
        raw = f"{self.at.isoformat()}~{self.id}".encode()
        return base64.urlsafe_b64encode(raw).decode().rstrip("=")

    @staticmethod
    def parse(value: str) -> "Cursor":
        try:
            padded = value + "=" * (-len(value) % 4)
            at, _, ident = base64.urlsafe_b64decode(padded).decode().partition("~")
            cursor = Cursor(datetime.fromisoformat(at), uuid.UUID(ident))
        except (ValueError, binascii.Error, UnicodeDecodeError) as exc:
            raise _bad_cursor() from exc
        if cursor.at.tzinfo is None:
            raise _bad_cursor()
        return cursor


@dataclass(frozen=True)
class _Row:
    at: datetime
    id: uuid.UUID
    item: dict[str, Any]


def _bad_cursor() -> AppError:
    return AppError("invalid_cursor", "This page cursor is not valid; start from the first page", 422)


def _out_of_ten(value: float, out_of: float) -> float:
    return round(value * SCALE / out_of, 1)


Column = ColumnElement[Any] | QueryableAttribute[Any]


def _page(query: Select, at: Column, ident: Column, before: Cursor | None, limit: int) -> Select:
    if before is not None:
        query = query.where(or_(at < before.at, and_(at == before.at, ident < before.id)))
    return query.order_by(at.desc(), ident.desc()).limit(limit + 1)


async def _speaking(
    session: AsyncSession, user_id: uuid.UUID, before: Cursor | None, limit: int
) -> list[_Row]:
    query = (
        select(MissionRun, TilmateTask, Assessment)
        .join(TilmateTask, TilmateTask.id == MissionRun.tilmate_task_id)
        .outerjoin(Assessment, Assessment.run_id == MissionRun.id)
        .where(
            MissionRun.user_id == user_id,
            MissionRun.finished_at.is_not(None),
            # A level check is not a mission.
            MissionRun.tilmate_task_id != PLACEMENT_TASK_ID,
        )
    )
    rows = await session.execute(_page(query, MissionRun.finished_at, MissionRun.id, before, limit))
    return [_Row(run.finished_at, run.id, _speaking_item(run, task, a)) for run, task, a in rows.all()]


def _speaking_item(run: MissionRun, task: TilmateTask, assessment: Assessment | None) -> dict[str, Any]:
    status = assessment.status if assessment is not None else None
    report = assessment.report if status == DONE and assessment is not None else None
    total = report.get("total") if report else None
    return {
        "kind": "speaking",
        "title": task.title,
        "level": task.level,
        "status": {DONE: STATUS_DONE, PARTIAL: STATUS_PARTIAL, BLOCKED: STATUS_NO_SCORE}.get(
            status or "", STATUS_GRADING
        ),
        "score": None if report is None or total is None else _out_of_ten(total, _speaking_scale(report)),
        "band": report.get("band") if report else None,
        "open": {"run_id": str(run.id)},
    }


def _speaking_scale(report: dict[str, Any]) -> float:
    """What a speaking total is out of: 10 since 8 Dec 2026, 6 before."""
    return float(report.get("max_total") or LEGACY_MAX_TOTAL)


async def _comprehension(
    session: AsyncSession, user_id: uuid.UUID, before: Cursor | None, limit: int
) -> list[_Row]:
    query = (
        select(ComprehensionRun, LibraryItem)
        .outerjoin(
            LibraryItem,
            and_(LibraryItem.source == ComprehensionRun.source, LibraryItem.id == ComprehensionRun.item_id),
        )
        .where(ComprehensionRun.user_id == user_id)
    )
    rows = await session.execute(
        _page(query, ComprehensionRun.finished_at, ComprehensionRun.id, before, limit)
    )
    return [_Row(run.finished_at, run.id, _comprehension_item(run, item)) for run, item in rows.all()]


def _comprehension_item(run: ComprehensionRun, item: LibraryItem | None) -> dict[str, Any]:
    payload = item.payload if item is not None else {}
    return {
        "kind": run.source,
        "title": str(payload.get("title_en") or run.item_id),
        "level": item.level if item is not None else None,
        "status": STATUS_DONE,
        "score": _out_of_ten(run.correct, run.total) if run.total > 0 else None,
        "band": None,
        "open": {
            "source": run.source,
            "item_id": run.item_id,
            "mission_id": str(run.mission_id) if run.mission_id else None,
            # A retired or missing item cannot be matched: its answers are shown as changed.
            "result": result_view(run, item.payload_hash if item is not None else ""),
        },
    }


async def _writing(
    session: AsyncSession, user_id: uuid.UUID, before: Cursor | None, limit: int
) -> list[_Row]:
    at = func.coalesce(WritingAttempt.graded_at, WritingAttempt.created_at)
    query = (
        select(WritingAttempt, WritingTask, at)
        .join(WritingTask, WritingTask.id == WritingAttempt.task_id)
        .where(WritingAttempt.user_id == user_id)
    )
    rows = await session.execute(_page(query, at, WritingAttempt.id, before, limit))
    return [_Row(when, attempt.id, _writing_item(attempt, task)) for attempt, task, when in rows.all()]


def _writing_status(attempt: WritingAttempt) -> str:
    if attempt.status == GRADED and attempt.total is not None:
        return STATUS_DONE
    if attempt.status in (QUEUED, GRADING):
        return STATUS_GRADING
    return STATUS_NO_SCORE


def _writing_item(attempt: WritingAttempt, task: WritingTask) -> dict[str, Any]:
    status = _writing_status(attempt)
    graded = status == STATUS_DONE and attempt.total is not None
    return {
        "kind": "writing",
        "title": task.title,
        "level": task.level,
        "status": status,
        "score": _out_of_ten(attempt.total, WRITING_MAX_TOTAL)
        if graded and attempt.total is not None
        else None,
        "band": attempt.band if graded else None,
        "open": {"task_id": attempt.task_id, "attempt_id": str(attempt.id)},
    }


async def full_history(
    session: AsyncSession, user_id: uuid.UUID, limit: int, before: str | None
) -> dict[str, Any]:
    """One page of every finished mission, newest first, with a cursor for the next page (null at the end)."""
    cursor = Cursor.parse(before) if before is not None else None
    rows = [
        *await _speaking(session, user_id, cursor, limit),
        *await _comprehension(session, user_id, cursor, limit),
        *await _writing(session, user_id, cursor, limit),
    ]
    # uuid strings sort as Postgres sorts uuids, so ties break the same way in every query.
    rows.sort(key=lambda r: (r.at, str(r.id)), reverse=True)
    page = rows[:limit]
    items = [{"id": str(r.id), "finished_at": r.at.isoformat(), **r.item} for r in page]
    more = len(rows) > limit
    return {"items": items, "next": Cursor(page[-1].at, page[-1].id).encode() if more and page else None}
