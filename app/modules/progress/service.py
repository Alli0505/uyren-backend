"""History, streaks, trends and level completion for one learner."""

import uuid
from collections import Counter, defaultdict
from collections.abc import Sequence
from datetime import date, datetime
from typing import Any

from sqlalchemy import Float, and_, cast, func, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.modules.assessment.models import DONE, Assessment
from app.modules.assessment.report import (
    AREA_MAX,
    LEGACY_MAX_TOTAL,
    MAX_TOTAL,
    SIX_SKILLS,
    normalised_area_score,
    normalised_total,
)
from app.modules.comprehension.models import ComprehensionRun
from app.modules.content.models import TilmateTask
from app.modules.curriculum.builder import LEVELS
from app.modules.curriculum.service import path_for
from app.modules.mission.runs import MissionRun, MissionTurn
from app.modules.mission.script import PLACEMENT_TASK_ID
from app.modules.placement.levelup import path_completed
from app.modules.practice.skills import skills
from app.modules.progress.days import Streak, local_day, streaks, week
from app.modules.progress.passed import passed_sessions
from app.modules.writing.models import GRADED, WritingAttempt

TREND_SIZE = 10
AREAS = ("task", "fluency", "language", "pronunciation")
SKILL_AREAS = ("pronunciation", "intonation", "cover", "fluency", "grammar", "vocabulary")
# A six-skill report's skill also counts toward the area older apps show.
AREA_OF = {"cover": "task", "grammar": "language", "vocabulary": "language", "intonation": "pronunciation"}

# A level check is not a mission: it never counts towards streaks, totals or clips.
_MISSION = MissionRun.tilmate_task_id != PLACEMENT_TASK_ID
_ENGLISH_TURN = and_(
    MissionTurn.rescue.is_(False),
    MissionTurn.text != "",
    func.jsonb_typeof(MissionTurn.languages["en"]) == "number",
    cast(MissionTurn.languages["en"].astext, Float) >= 0.5,
    MissionTurn.audio_key.is_not(None),
)


async def history(
    session: AsyncSession, user_id: uuid.UUID, limit: int, before: uuid.UUID | None
) -> dict[str, Any]:
    query = (
        select(MissionRun, TilmateTask, Assessment)
        .join(TilmateTask, TilmateTask.id == MissionRun.tilmate_task_id)
        .outerjoin(Assessment, Assessment.run_id == MissionRun.id)
        .where(MissionRun.user_id == user_id, MissionRun.finished_at.is_not(None))
        .order_by(MissionRun.finished_at.desc(), MissionRun.id.desc())
        .limit(limit + 1)
    )
    if before is not None:
        anchor = await session.get(MissionRun, before)
        if anchor is None or anchor.user_id != user_id or anchor.finished_at is None:
            raise AppError("invalid_cursor", "This page cursor is not valid; start from the first page", 422)
        query = query.where(tuple_(MissionRun.finished_at, MissionRun.id) < (anchor.finished_at, anchor.id))
    rows = (await session.execute(query)).all()
    items = [_history_item(run, task, assessment) for run, task, assessment in rows[:limit]]
    return {"items": items, "next": items[-1]["id"] if len(rows) > limit else None}


def _history_item(run: MissionRun, task: TilmateTask, assessment: Assessment | None) -> dict[str, Any]:
    report = assessment.report if assessment is not None and assessment.status == DONE else None
    return {
        "id": str(run.id),
        "task_id": task.id,
        "title": task.title,
        "level": task.level,
        "finished_at": run.finished_at.isoformat() if run.finished_at else None,
        "report_status": assessment.status if assessment is not None else "queued",
        "total": report.get("total") if report else None,
        # What `total` is out of: 6 for reports graded before 8 Dec 2026, 10 since.
        "max_total": (report.get("max_total") or LEGACY_MAX_TOTAL) if report else None,
        "band": report.get("band") if report else None,
    }


async def turn_audio_key(
    session: AsyncSession, user_id: uuid.UUID, run_id: uuid.UUID, index: int
) -> str | None:
    return await session.scalar(
        select(MissionTurn.audio_key)
        .join(MissionRun, MissionRun.id == MissionTurn.run_id)
        .where(MissionTurn.run_id == run_id, MissionTurn.index == index, MissionRun.user_id == user_id)
    )


async def finished_days(session: AsyncSession, user_id: uuid.UUID) -> Counter[date]:
    """Finished missions per Kazakhstan day (level checks excluded), listening, reading and graded texts
    included: what streaks are made of (docs/listening-reading-v1.md, docs/writing-v1.md)."""
    finished = (
        await session.scalars(
            select(MissionRun.finished_at).where(
                MissionRun.user_id == user_id, MissionRun.finished_at.is_not(None), _MISSION
            )
        )
    ).all()
    answered = (
        await session.scalars(select(ComprehensionRun.finished_at).where(ComprehensionRun.user_id == user_id))
    ).all()
    written = (
        await session.scalars(
            select(WritingAttempt.graded_at).where(
                WritingAttempt.user_id == user_id, WritingAttempt.status == GRADED
            )
        )
    ).all()
    moments = [*finished, *answered, *written]
    return Counter(local_day(moment) for moment in moments if moment is not None)


async def recent_finished_days(
    session: AsyncSession, user_ids: Sequence[uuid.UUID], since: datetime
) -> dict[uuid.UUID, set[date]]:
    """Kazakhstan days with a finished mission since `since`, for many learners in one query."""
    rows = await session.execute(
        select(MissionRun.user_id, MissionRun.finished_at).where(
            MissionRun.user_id.in_(user_ids), MissionRun.finished_at >= since, _MISSION
        )
    )
    answered = await session.execute(
        select(ComprehensionRun.user_id, ComprehensionRun.finished_at).where(
            ComprehensionRun.user_id.in_(user_ids), ComprehensionRun.finished_at >= since
        )
    )
    written = await session.execute(
        select(WritingAttempt.user_id, WritingAttempt.graded_at).where(
            WritingAttempt.user_id.in_(user_ids),
            WritingAttempt.status == GRADED,
            WritingAttempt.graded_at >= since,
        )
    )
    days: dict[uuid.UUID, set[date]] = defaultdict(set)
    for user_id, finished_at in [*rows, *answered, *written]:
        days[user_id].add(local_day(finished_at))
    return days


async def streak_of(session: AsyncSession, user_id: uuid.UUID, now: datetime) -> Streak:
    return streaks(set(await finished_days(session, user_id)), local_day(now))


async def progress(session: AsyncSession, user_id: uuid.UUID, level: str, now: datetime) -> dict[str, Any]:
    counts = await finished_days(session, user_id)
    today = local_day(now)
    streak = streaks(set(counts), today)
    spoken_ms = await session.scalar(
        select(func.coalesce(func.sum(MissionTurn.duration_ms), 0))
        .join(MissionRun, MissionRun.id == MissionTurn.run_id)
        .where(MissionRun.user_id == user_id, _MISSION)
    )
    trend, averages = await _trend_and_areas(session, user_id)
    areas = {key: value for key, value in averages.items() if key != "skills"}
    return {
        "streak": {"days": streak.days, "today_done": streak.today_done, "best": streak.best},
        "week": [{"date": d.date.isoformat(), "missions": d.missions} for d in week(counts, today)],
        "totals": {"missions": counts.total(), "minutes_spoken": int(spoken_ms) // 60_000},
        "trend": trend,
        "areas": areas,
        "skill_areas": averages["skills"],  # the six skills, from six-skill reports only
        "scale": {"max_total": MAX_TOTAL, "area_max": AREA_MAX},  # what `trend` and `areas` are out of
        "level": await _level(session, user_id, level),
        "skills": await skills(session, user_id, level),  # grammar and vocabulary (docs/practice-v1.md)
        "sessions": await passed_sessions(session, user_id, level),  # passed with 80+, per skill
    }


async def _trend_and_areas(
    session: AsyncSession, user_id: uuid.UUID
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    rows = (
        await session.execute(
            select(MissionRun.id, MissionRun.finished_at, Assessment.report)
            .join(Assessment, Assessment.run_id == MissionRun.id)
            .where(
                MissionRun.user_id == user_id, Assessment.status == DONE, MissionRun.finished_at.is_not(None)
            )
            .order_by(MissionRun.finished_at.desc(), MissionRun.id.desc())
            .limit(TREND_SIZE)
        )
    ).all()
    rows = list(reversed(rows))
    trend = [
        {"run_id": str(run_id), "finished_at": finished_at.isoformat(), "total": normalised_total(report)}
        for run_id, finished_at, report in rows
    ]
    scores: dict[str, list[float]] = {area: [] for area in AREAS}
    skills: dict[str, list[float]] = {skill: [] for skill in SKILL_AREAS}
    for _, _, report in rows:
        for area in report.get("areas", []):
            score = None if area.get("not_scored") else normalised_area_score(area)
            if score is None:
                continue
            if area.get("id") in skills and report.get("version") == SIX_SKILLS:
                skills[area["id"]].append(score)
            key = AREA_OF.get(area.get("id"), area.get("id"))
            if key in scores:
                scores[key].append(score)
    mean = lambda v: round(sum(v) / len(v), 2) if v else None  # noqa: E731
    areas = {area: mean(v) for area, v in scores.items()}
    return trend, {**areas, "skills": {skill: mean(v) for skill, v in skills.items()}}


async def _level(session: AsyncSession, user_id: uuid.UUID, level: str) -> dict[str, Any]:
    path = await path_for(session, user_id, level, writing=True)
    units = path["units"]
    passed = sum(1 for unit in units if unit["passed"])
    # The same rule that moves the learner up: «complete» only when every mission of the level is done.
    completed = path_completed(path)
    index = LEVELS.index(level)
    return {
        "code": level,
        "units_passed": passed,
        "units_total": len(units),
        # Daily sets (docs/daily-sets-v1.md): the level's missions, every kind.
        "missions_done": path["done"],
        "missions_total": path["total"],
        "completed": completed,
        "next": LEVELS[index + 1] if index + 1 < len(LEVELS) else None,
        "clips": await _clips(session, user_id, level) if completed else None,
    }


async def _clips(session: AsyncSession, user_id: uuid.UUID, level: str) -> dict[str, Any] | None:
    base = (
        select(MissionTurn.run_id, MissionTurn.index, MissionRun.finished_at)
        .join(MissionRun, MissionRun.id == MissionTurn.run_id)
        .where(MissionRun.user_id == user_id, MissionRun.finished_at.is_not(None), _ENGLISH_TURN, _MISSION)
    )
    first = (
        await session.execute(
            base.order_by(MissionRun.finished_at, MissionRun.id, MissionTurn.index).limit(1)
        )
    ).first()
    latest = (
        await session.execute(
            base.join(TilmateTask, TilmateTask.id == MissionRun.tilmate_task_id)
            .where(TilmateTask.level == level)
            .order_by(MissionRun.finished_at.desc(), MissionRun.id.desc(), MissionTurn.index)
            .limit(1)
        )
    ).first()
    if first is None or latest is None:
        return None

    def clip(row: Any) -> dict[str, Any]:
        return {"run_id": str(row.run_id), "index": row.index, "date": local_day(row.finished_at).isoformat()}

    return {"first": clip(first), "latest": clip(latest)}
