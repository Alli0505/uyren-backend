"""Creating and publishing curriculum versions, and computing a learner's path through a level."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.modules.content.models import TilmateTask
from app.modules.curriculum.builder import TaskRef, build_draft
from app.modules.curriculum.models import ARCHIVED, DRAFT, PUBLISHED, CurriculumVersion, Mission, Unit
from app.modules.mission.runs import finished_task_ids


async def create_draft_from_mirror(session: AsyncSession, label: str, now: datetime) -> CurriculumVersion:
    tasks = (await session.scalars(select(TilmateTask).where(TilmateTask.retired_at.is_(None)))).all()
    if not tasks:
        raise AppError("content_empty", "The task mirror is empty; run the tilmate sync first", 409)
    plans = build_draft([TaskRef(t.id, t.level, t.type_ord, t.theme) for t in tasks])
    version = CurriculumVersion(label=label, status=DRAFT)
    session.add(version)
    await session.flush()
    for plan in plans:
        unit = Unit(
            version_id=version.id,
            level=plan.level,
            position=plan.order,
            theme=plan.theme,
            title_kk=plan.title_kk,
            title_ru=plan.title_ru,
            can_do_kk=plan.can_do_kk,
            can_do_ru=plan.can_do_ru,
        )
        session.add(unit)
        await session.flush()
        session.add_all(
            Mission(unit_id=unit.id, position=i, kind=m.kind, tilmate_task_id=m.task_id)
            for i, m in enumerate(plan.missions, start=1)
        )
    await session.commit()
    return version


async def publish(session: AsyncSession, version_id: int, now: datetime) -> None:
    version = await session.get(CurriculumVersion, version_id)
    if version is None:
        raise AppError("not_found", "No such curriculum version", 404)
    if version.status != DRAFT:
        raise AppError(
            "not_draft", f"Only a draft can be published; version {version_id} is {version.status}", 409
        )
    await session.execute(
        update(CurriculumVersion).where(CurriculumVersion.status == PUBLISHED).values(status=ARCHIVED)
    )
    version.status = PUBLISHED
    version.published_at = now
    await session.commit()


async def published_version(session: AsyncSession) -> CurriculumVersion | None:
    return await session.scalar(
        select(CurriculumVersion)
        .where(CurriculumVersion.status == PUBLISHED)
        .order_by(CurriculumVersion.id.desc())
    )


def _mission_view(mission: Mission, task: TilmateTask, state: str) -> dict[str, Any]:
    payload = task.payload
    return {
        "id": str(mission.id),
        "task_id": task.id,
        "kind": mission.kind,
        "state": state,
        "title_en": payload["title_en"],
        "type_name_kk": payload.get("type_name_kk"),
        "type_name_ru": payload.get("type_name_ru"),
    }


async def path_for(session: AsyncSession, user_id: uuid.UUID, level: str) -> dict[str, Any]:
    version = await published_version(session)
    if version is None:
        return {"level": level, "version": None, "units": [], "next": None}
    rows = (
        await session.execute(
            select(Unit, Mission, TilmateTask)
            .join(Mission, Mission.unit_id == Unit.id)
            .join(TilmateTask, TilmateTask.id == Mission.tilmate_task_id)
            .where(Unit.version_id == version.id, Unit.level == level)
            .order_by(Unit.position, Mission.position)
        )
    ).all()
    done = await finished_task_ids(session, user_id)

    units: list[dict[str, Any]] = []
    next_mission = None
    for unit, mission, task in rows:
        if not units or units[-1]["id"] != str(unit.id):
            # The first unit is always open; a later unit opens once the previous unit is passed.
            units.append(_unit_view(unit, unlocked=not units or _passed(units[-1])))
        view = units[-1]
        finished = task.id in done
        if mission.kind == "checkpoint":
            view["checkpoint"] = "done" if finished else ("retired" if task.retired_at else "open")
        if task.retired_at is not None:
            continue  # retired tasks leave the path, but a checkpoint passed earlier still counts
        if finished:
            state = "done"
        elif view["unlocked"] and next_mission is None:
            state = "now"
        else:
            state = "locked"  # strictly in order: the mission before it must be finished first
        item = _mission_view(mission, task, state)
        next_mission = next_mission or (item if state == "now" else None)
        view["missions"].append(item)
        view["total"] += 1
        view["done"] += state == "done"

    visible = [view for view in units if view["missions"]]
    for view in visible:
        view["passed"] = _passed(view)
        del view["checkpoint"], view["unlocked"]
    return {"level": level, "version": version.label, "units": visible, "next": next_mission}


def _passed(view: dict[str, Any]) -> bool:
    """Passed: the checkpoint is done, or the checkpoint was retired and the last mission is done."""
    if view["checkpoint"] == "done":
        return True
    if view["checkpoint"] == "retired":
        return bool(view["missions"]) and view["missions"][-1]["state"] == "done"
    return False


def _unit_view(unit: Unit, unlocked: bool) -> dict[str, Any]:
    return {
        "id": str(unit.id),
        "position": unit.position,
        "theme": unit.theme,
        "title_kk": unit.title_kk,
        "title_ru": unit.title_ru,
        "can_do_kk": unit.can_do_kk,
        "can_do_ru": unit.can_do_ru,
        "missions": [],
        "done": 0,
        "total": 0,
        "unlocked": unlocked,
        "checkpoint": "open",
    }
