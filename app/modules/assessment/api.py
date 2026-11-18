"""`/v1/runs/{id}/report` and `/v1/mistakes`: a learner reads only their own."""

import uuid

from fastapi import APIRouter
from sqlalchemy import select

from app.core.deps import SessionDep
from app.core.errors import AppError, envelope
from app.modules.assessment.models import QUEUED, Assessment, Mistake
from app.modules.identity.deps import CurrentUser
from app.modules.mission.runs import MissionRun

router = APIRouter(prefix="/v1", tags=["assessment"])
MISTAKES_PAGE = 100


@router.get("/runs/{run_id}/report")
async def get_report(run_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> dict:
    run = await session.get(MissionRun, run_id)
    if run is None or run.user_id != user.id:
        raise AppError("not_found", "No such run", 404)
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
    items = [
        {
            "id": str(m.id),
            "run_id": str(m.run_id),
            "turn": m.turn_index,
            "original": m.original,
            "better": m.better,
            "why_kk": m.why_kk,
            "why_ru": m.why_ru,
            "next_review_at": m.next_review_at.isoformat(),
        }
        for m in rows
    ]
    return envelope({"items": items})
