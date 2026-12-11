"""Opens, closes and skips detours after each graded run (docs/detours-v1.md)."""

import logging
import uuid
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.modules.assessment.models import DONE, Assessment
from app.modules.assessment.report import Report, is_weak, stored_report
from app.modules.content.models import TilmateTask
from app.modules.curriculum.models import Mission, Unit
from app.modules.curriculum.service import published_version
from app.modules.mission.runs import AccountClosed, MissionRun, lock_live_run_owner
from app.modules.review.models import DONE as DETOUR_DONE
from app.modules.review.models import OPEN, SKIPPED, Detour

logger = logging.getLogger("uyren.review")

MISTAKES = "mistakes"
AREA_ORDER = ("task", "language", "fluency", "pronunciation")  # first weak one wins
# Six-skill reports name skills; a detour's reason stays one of the four the app knows.
REASON_FOR = {"cover": "task", "grammar": "language", "vocabulary": "language", "intonation": "pronunciation"}
MISTAKES_FOR_DETOUR = 3
REASON_REST = timedelta(days=3)
OPEN_WITHIN = timedelta(days=1)  # only a run finished this recently may open a detour


async def after_report(session: AsyncSession, run_id: uuid.UUID, report: Report, now: datetime) -> None:
    """Closes the detour this run completed, then opens a new one if the reports call for it.

    Safe to call more than once for the same run. Nothing is written for a deleted learner."""
    try:
        await lock_live_run_owner(session, run_id)
    except AccountClosed:
        await session.rollback()
        return
    run = await session.get(MissionRun, run_id)
    if run is None or run.finished_at is None:
        await session.rollback()
        return
    await session.execute(
        update(Detour)
        .where(
            Detour.user_id == run.user_id,
            Detour.status == OPEN,
            Detour.tilmate_task_id == run.tilmate_task_id,
            Detour.opened_at < run.started_at,
        )
        .values(status=DETOUR_DONE, closed_at=now, closed_run_id=run.id)
    )
    if report.status == DONE:
        await _maybe_open(session, run, report, now)
    await session.commit()


async def _maybe_open(session: AsyncSession, run: MissionRun, report: Report, now: datetime) -> None:
    already = await session.scalar(
        select(Detour.id).where(
            (Detour.source_run_id == run.id) | ((Detour.user_id == run.user_id) & (Detour.status == OPEN))
        )
    )
    if already is not None:
        return
    resting = set(
        (
            await session.scalars(
                select(Detour.reason).where(
                    Detour.user_id == run.user_id, Detour.opened_at > now - REASON_REST
                )
            )
        ).all()
    )
    if run.finished_at < now - OPEN_WITHIN:  # a late retry must not send the learner back a week
        return
    latest = await _latest_done_reports(session, run.user_id)
    reasons = _reasons(report, latest)
    reason = next((r for r, _ in reasons if r not in resting), None)
    if reason is None:
        return
    task_id = next(t for r, t in reasons if r == reason) or run.tilmate_task_id
    try:
        async with session.begin_nested():  # a concurrent grading may have opened one first
            session.add(
                Detour(
                    user_id=run.user_id,
                    tilmate_task_id=task_id,
                    reason=reason,
                    source_run_id=run.id,
                    status=OPEN,
                    opened_at=now,
                )
            )
    except IntegrityError:
        logger.info("Detour for run %s not opened: another one is already open", run.id)


async def _latest_done_reports(session: AsyncSession, user_id: uuid.UUID) -> list[tuple[Report, str]]:
    """The learner's two latest `done` reports with their tasks, newest first (ties by run id).

    Taken over all runs, not relative to the run just graded, so runs graded out of order still count."""
    rows = (
        await session.execute(
            select(Assessment.report, MissionRun.tilmate_task_id)
            .join(MissionRun, MissionRun.id == Assessment.run_id)
            .where(MissionRun.user_id == user_id, Assessment.status == DONE)
            .order_by(MissionRun.finished_at.desc(), MissionRun.id.desc())
            .limit(2)
        )
    ).all()
    return [(stored_report(raw), task_id) for raw, task_id in rows if raw]


def _weak_areas(report: Report) -> set[str]:
    """Reasons of the areas / skills scored below 60 % of their own maximum: an old report and a new one are
    compared fairly (a skill maps to its area: cover → task, grammar and vocabulary → language)."""
    return {REASON_FOR.get(a.id, a.id) for a in report.areas if is_weak(a)}


def _reasons(report: Report, latest: list[tuple[Report, str]]) -> list[tuple[str, str | None]]:
    """Every (reason, task to redo) in priority order. `None` = the graded run's own task."""
    reasons: list[tuple[str, str | None]] = (
        [(MISTAKES, None)] if len(report.corrections) >= MISTAKES_FOR_DETOUR else []
    )
    if len(latest) == 2:
        (newest, newest_task), (older, _) = latest
        both = _weak_areas(newest) & _weak_areas(older)
        reasons.extend((a, newest_task) for a in AREA_ORDER if a in both)
    return reasons


async def open_detour(session: AsyncSession, user_id: uuid.UUID) -> dict[str, Any] | None:
    """The learner's open detour as the path shows it, or None."""
    row = (
        await session.execute(
            select(Detour, TilmateTask)
            .join(TilmateTask, TilmateTask.id == Detour.tilmate_task_id)
            .where(Detour.user_id == user_id, Detour.status == OPEN)
        )
    ).first()
    if row is None:
        return None
    detour, task = row
    version = await published_version(session)
    mission_id = (
        await session.scalar(
            select(Mission.id)
            .join(Unit, Unit.id == Mission.unit_id)
            .where(Unit.version_id == version.id, Mission.tilmate_task_id == task.id)
            .order_by(Unit.position, Mission.position)
            .limit(1)
        )
        if version is not None
        else None
    )
    return {
        "id": str(detour.id),
        "reason": detour.reason,
        "task_id": task.id,
        "mission_id": str(mission_id) if mission_id else None,
        "title_en": task.payload.get("title_en", ""),
        "type_name_kk": task.payload.get("type_name_kk"),
        "type_name_ru": task.payload.get("type_name_ru"),
        "type_name_en": task.payload.get("type_name_en"),
        "opened_at": detour.opened_at.isoformat(),
    }


async def skip(session: AsyncSession, user_id: uuid.UUID, detour_id: uuid.UUID, now: datetime) -> None:
    detour = await session.scalar(
        select(Detour).where(Detour.id == detour_id, Detour.user_id == user_id).with_for_update()
    )
    if detour is None:
        raise AppError("not_found", "No such detour", 404)
    if detour.status != OPEN:
        raise AppError("not_open", "This detour is already done or skipped", 409)
    detour.status = SKIPPED
    detour.closed_at = now
    await session.commit()
