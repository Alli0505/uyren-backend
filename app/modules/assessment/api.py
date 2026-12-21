"""`/v1/runs/{id}/report` and `/v1/mistakes`: a learner reads only their own."""

import uuid

from fastapi import APIRouter
from sqlalchemy import select

from app.core.deps import SessionDep
from app.core.errors import AppError, envelope
from app.modules.assessment.models import DONE, QUEUED, Assessment, Mistake
from app.modules.assessment.report import MAX_TOTAL, normalised_total
from app.modules.identity.deps import POLLING, CurrentUser
from app.modules.mission.runs import MissionRun
from app.modules.mission.script import PLACEMENT_TASK_ID
from app.modules.review.warmup import mistake_view

router = APIRouter(prefix="/v1", tags=["assessment"])
MISTAKES_PAGE = 100
HISTORY_LIMIT = 20


@router.get("/runs/{run_id}/report", dependencies=POLLING)
async def get_report(run_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> dict:
    run = await session.get(MissionRun, run_id)
    if run is None or run.user_id != user.id or run.tilmate_task_id == PLACEMENT_TASK_ID:
        raise AppError("not_found", "No such run", 404)  # a level check has no report
    # True once older than the retention period: only the scores are left (docs/retention-v1.md).
    erased = {"content_erased": run.content_erased_at is not None}
    if run.finished_at is None:
        return envelope({"status": "unfinished", "report": None, **erased})
    assessment = await session.scalar(select(Assessment).where(Assessment.run_id == run_id))
    if assessment is None:
        return envelope({"status": QUEUED, "report": None, **erased})
    report = assessment.report
    if assessment.status == DONE and isinstance(report, dict):
        # The history mixes reports, so it is always on the current scale, whatever this report's own is.
        report = {**report, "history": await _history(session, run), "history_max_total": MAX_TOTAL}
    return envelope({"status": assessment.status, "report": report, **erased})


async def _history(session: SessionDep, run: MissionRun) -> list[float]:
    """Totals of the learner's earlier graded answers to the same task, oldest first (tilmate's `history`),
    each brought to the current scale by its own `max_total`."""
    rows = await session.scalars(
        select(Assessment.report)
        .join(MissionRun, MissionRun.id == Assessment.run_id)
        .where(
            MissionRun.user_id == run.user_id,
            MissionRun.tilmate_task_id == run.tilmate_task_id,
            MissionRun.id != run.id,
            MissionRun.finished_at < run.finished_at,
            Assessment.status == DONE,
        )
        .order_by(MissionRun.finished_at.desc())
        .limit(HISTORY_LIMIT)
    )
    totals = (normalised_total(report) for report in reversed(rows.all()))
    return [total for total in totals if total is not None]


@router.get("/mistakes")
async def list_mistakes(user: CurrentUser, session: SessionDep) -> dict:
    rows = (
        await session.scalars(
            select(Mistake)
            .where(Mistake.user_id == user.id)
            .order_by(Mistake.created_at.desc())
            .limit(MISTAKES_PAGE)
        )
    ).all()
    return envelope({"items": [mistake_view(m) for m in rows]})
