"""Speaking progress for Прогресс (docs/progress-v1.md)."""

import uuid
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.assessment.models import DONE, Assessment
from app.modules.mission.runs import MissionRun
from app.modules.mission.script import PLACEMENT_TASK_ID

RECENT_ANSWERS = 5


async def speaking_skill(session: AsyncSession, user_id: uuid.UUID) -> dict[str, Any]:
    """`done`: distinct tasks with a graded answer; `recent_total`: mean total of the last five graded answers
    (out of 6), null before any. The level check is not a mission and never counts."""
    graded = (
        MissionRun.user_id == user_id,
        MissionRun.finished_at.is_not(None),
        MissionRun.tilmate_task_id != PLACEMENT_TASK_ID,
        Assessment.status == DONE,
    )
    joined = Assessment.run_id == MissionRun.id
    done = await session.scalar(
        select(func.count(func.distinct(MissionRun.tilmate_task_id))).join(Assessment, joined).where(*graded)
    )
    reports = (
        await session.scalars(
            select(Assessment.report)
            .join(MissionRun, joined)
            .where(*graded)
            .order_by(MissionRun.finished_at.desc(), MissionRun.id.desc())
            .limit(RECENT_ANSWERS)
        )
    ).all()
    totals = [_total(report) for report in reports]
    scored = [total for total in totals if total is not None]
    return {"done": int(done or 0), "recent_total": round(sum(scored) / len(scored), 2) if scored else None}


def _total(report: dict[str, Any] | None) -> float | None:
    """A report's total, when it has a number for one (an older report may not)."""
    total = (report or {}).get("total")
    return float(total) if isinstance(total, int | float) and not isinstance(total, bool) else None
