"""Sessions passed with a good grade, for the skills on Прогресс (docs/progress-v1.md, "Passed sessions").

A session is a mission of the level's published path. It is passed once its best result is 60 of 100 or
more, whenever it was done: results are kept by task, so a new curriculum version keeps them."""

import uuid
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.assessment.models import DONE, Assessment
from app.modules.assessment.report import MAX_TOTAL as SPEAKING_MAX_TOTAL
from app.modules.assessment.report import normalised_total
from app.modules.comprehension.models import ComprehensionRun
from app.modules.content.models import TilmateTask
from app.modules.content.writing_models import WritingTask
from app.modules.curriculum.models import (
    LISTENING,
    PUBLISHED,
    READING,
    WRITING,
    CurriculumVersion,
    Mission,
    Unit,
)
from app.modules.library.models import LibraryItem
from app.modules.mission.runs import MissionRun
from app.modules.writing.models import GRADED, WritingAttempt
from app.modules.writing.report import MAX_TOTAL as WRITING_MAX_TOTAL

PASS_SCORE = 60  # of 100 (owner, 15 Dec 2026; was 80)
SPEAKING = "speaking"
SKILLS = (SPEAKING, LISTENING, READING, WRITING)

# (skill, the task, clip, text or writing task it opens)
Session = tuple[str, str]


async def _sessions(session: AsyncSession, level: str) -> list[Session]:
    """Every live mission of the level's published path."""
    rows = await session.execute(
        select(Mission.kind, Mission.tilmate_task_id, Mission.library_id, Mission.writing_task_id)
        .join(Unit, Unit.id == Mission.unit_id)
        .join(CurriculumVersion, CurriculumVersion.id == Unit.version_id)
        .outerjoin(TilmateTask, TilmateTask.id == Mission.tilmate_task_id)
        .outerjoin(
            LibraryItem,
            (LibraryItem.source == Mission.library_source) & (LibraryItem.id == Mission.library_id),
        )
        .outerjoin(WritingTask, WritingTask.id == Mission.writing_task_id)
        .where(
            CurriculumVersion.status == PUBLISHED,
            Unit.level == level,
            or_(Mission.tilmate_task_id.is_(None), TilmateTask.retired_at.is_(None)),
            or_(Mission.library_id.is_(None), LibraryItem.retired_at.is_(None)),
            or_(Mission.writing_task_id.is_(None), WritingTask.retired_at.is_(None)),
        )
    )
    return [
        (kind if kind in (LISTENING, READING, WRITING) else SPEAKING, task or item or text)
        for kind, task, item, text in rows.all()
    ]


async def _passed(session: AsyncSession, user_id: uuid.UUID) -> set[Session]:
    """What the learner has ever passed, on any level."""
    reports = await session.execute(
        select(MissionRun.tilmate_task_id, Assessment.report)
        .join(Assessment, Assessment.run_id == MissionRun.id)
        .where(MissionRun.user_id == user_id, Assessment.status == DONE)
    )
    spoken = {
        (SPEAKING, task_id)
        for task_id, report in reports.all()
        if (normalised_total(report) or 0) * 100 >= PASS_SCORE * SPEAKING_MAX_TOTAL
    }
    answered = await session.execute(
        select(ComprehensionRun.source, ComprehensionRun.item_id)
        .where(
            ComprehensionRun.user_id == user_id,
            ComprehensionRun.total > 0,
            ComprehensionRun.correct * 100 >= PASS_SCORE * ComprehensionRun.total,
        )
        .distinct()
    )
    written = await session.scalars(
        select(WritingAttempt.task_id)
        .where(WritingAttempt.user_id == user_id, WritingAttempt.status == GRADED)
        .group_by(WritingAttempt.task_id)
        .having(func.max(WritingAttempt.total) * 100 >= PASS_SCORE * WRITING_MAX_TOTAL)
    )
    return (
        spoken
        | {(source, item_id) for source, item_id in answered.all()}
        | {(WRITING, task_id) for task_id in written.all()}
    )


async def passed_sessions(session: AsyncSession, user_id: uuid.UUID, level: str) -> dict[str, Any]:
    """Per skill: sessions of the level passed with `PASS_SCORE` or more, of how many."""
    sessions = await _sessions(session, level)
    passed = await _passed(session, user_id)
    return {
        "pass_score": PASS_SCORE,
        **{
            skill: {
                "passed": sum(1 for s in sessions if s[0] == skill and s in passed),
                "total": sum(1 for s in sessions if s[0] == skill),
            }
            for skill in SKILLS
        },
    }
