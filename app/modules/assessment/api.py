"""`/v1/runs/{id}/report` and `/v1/mistakes`: a learner reads only their own."""

import uuid

from fastapi import APIRouter
from sqlalchemy import select

from app.core.deps import SessionDep
from app.core.errors import AppError, envelope
from app.modules.assessment.models import QUEUED, Assessment, Mistake
from app.modules.identity.deps import POLLING, CurrentUser
from app.modules.mission.runs import MissionRun
from app.modules.mission.script import PLACEMENT_TASK_ID
from app.modules.review.warmup import mistake_view

router = APIRouter(prefix="/v1", tags=["assessment"])
MISTAKES_PAGE = 100


@router.get("/runs/{run_id}/report", dependencies=POLLING)
async def get_report(run_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> dict:
    run = await session.get(MissionRun, run_id)
    if run is None or run.user_id != user.id or run.tilmate_task_id == PLACEMENT_TASK_ID:
        raise AppError("not_found", "No such run", 404)  # a level check has no report
    if run.finished_at is None:
        return envelope({"status": "unfinished", "report": None})
    assessment = await session.scalar(select(Assessment).where(Assessment.run_id == run_id))
    if assessment is None:
        return envelope({"status": QUEUED, "report": None})
    return envelope({"status": assessment.status, "report": assessment.report})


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
