"""What a finished set shows (docs/daily-sets-v1.md, "Set complete screen")."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.assessment.models import Assessment
from app.modules.assessment.report import MAX_TOTAL as SPEAKING_MAX_TOTAL
from app.modules.assessment.report import normalised_total
from app.modules.curriculum.access import SetAccess
from app.modules.curriculum.models import PUBLISHED, CurriculumVersion, Unit
from app.modules.curriculum.service import path_for
from app.modules.writing.report import MAX_TOTAL as WRITING_MAX_TOTAL

# Scores on the Set complete screen: speaking's own scale, writing brought to it.
SET_SCALE = SPEAKING_MAX_TOTAL

# Beyond this the set was done over more than one sitting: "in N minutes" would mislead.
MAX_MINUTES = 180


def _answers(missions: list[dict[str, Any]], kind: str) -> dict[str, int]:
    results = [m["last_result"] for m in missions if m["kind"] == kind and m.get("last_result")]
    return {"correct": sum(r["correct"] for r in results), "total": sum(r["total"] for r in results)}


def _mean(values: list[float]) -> float | None:
    return round(sum(values) / len(values), 1) if values else None


async def _spoke(session: AsyncSession, missions: list[dict[str, Any]]) -> float | None:
    run_ids = [
        uuid.UUID(m["last_run_id"])
        for m in missions
        if m["kind"] in ("task", "checkpoint") and m.get("last_run_id")
    ]
    if not run_ids:
        return None
    reports = (await session.scalars(select(Assessment.report).where(Assessment.run_id.in_(run_ids)))).all()
    return _mean([t for t in (normalised_total(r) for r in reports) if t is not None])


def _minutes(missions: list[dict[str, Any]]) -> int | None:
    times = [datetime.fromisoformat(m["done_at"]) for m in missions if m.get("done_at")]
    if len(times) < 2:
        return None
    minutes = round((max(times) - min(times)).total_seconds() / 60)
    return minutes if minutes <= MAX_MINUTES else None


async def set_summary(
    session: AsyncSession, user_id: uuid.UUID, unit_id: uuid.UUID, access: SetAccess
) -> dict[str, Any] | None:
    """None when `unit_id` is not a set of the published curriculum."""
    level = await session.scalar(
        select(Unit.level)
        .join(CurriculumVersion, CurriculumVersion.id == Unit.version_id)
        .where(Unit.id == unit_id, CurriculumVersion.status == PUBLISHED)
    )
    if level is None:
        return None
    units = (await path_for(session, user_id, level, writing=True, access=access))["units"]
    index = next((i for i, u in enumerate(units) if u["id"] == str(unit_id)), None)
    if index is None:
        return None
    unit = units[index]
    missions = unit["missions"]
    after = units[index + 1] if index + 1 < len(units) else None
    # Writing is graded out of 6 (tilmate's scale); the set shows it out of 10, beside speaking.
    written = [
        m["best_total"] * SET_SCALE / WRITING_MAX_TOTAL
        for m in missions
        if m["kind"] == "writing" and m.get("best_total") is not None
    ]
    return {
        "id": unit["id"],
        "position": unit["position"],
        "title": unit["title_en"],
        "passed": unit["passed"],
        "minutes": _minutes(missions),
        "listened": _answers(missions, "listening"),
        "read": _answers(missions, "reading"),
        "spoke": {"mean": await _spoke(session, missions), "max": SPEAKING_MAX_TOTAL},
        "wrote": {"mean": _mean(written), "max": SET_SCALE},
        "next": None
        if after is None
        else {
            "id": after["id"],
            "title": after["title_en"],
            "position": after["position"],
            "lock": after["lock"],
            "opens_at": after["opens_at"],
        },
    }
