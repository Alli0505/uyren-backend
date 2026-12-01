"""Launch backfill (docs/practice-v1.md): words from reports graded before the word list existed join each
learner's list, with first reviews spread over the next 7 days so nobody opens a wall of due words."""

from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.assessment.models import Assessment
from app.modules.assessment.report import Report
from app.modules.mission.runs import MissionRun
from app.modules.practice.models import LearnerWord
from app.modules.practice.words import collect_from_report

SPREAD_DAYS = 7


async def backfill_words(session: AsyncSession, now: datetime) -> int:
    """Adds the words of every done report; returns how many were new. Safe to run again."""
    before = await session.scalar(select(func.count()).select_from(LearnerWord)) or 0
    rows = await session.execute(
        select(MissionRun, Assessment.report)
        .join(Assessment, Assessment.run_id == MissionRun.id)
        .where(Assessment.status == "done", Assessment.report.is_not(None))
        .order_by(MissionRun.started_at, MissionRun.id)
    )
    for index, (run, raw) in enumerate(rows.all()):
        first_review = now + timedelta(days=1 + index % SPREAD_DAYS)
        await collect_from_report(session, run, Report.model_validate(raw), now, first_review)
    await session.commit()
    after = await session.scalar(select(func.count()).select_from(LearnerWord)) or 0
    return after - before
