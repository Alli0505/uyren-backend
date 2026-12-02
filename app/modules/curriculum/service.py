"""Creating and publishing curriculum versions, and computing a learner's path through a level."""

import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.modules.comprehension.runs import finished_item_ids
from app.modules.content.models import TilmateTask
from app.modules.curriculum.builder import ItemRef, TaskRef, build_draft, place_comprehension
from app.modules.curriculum.models import (
    ARCHIVED,
    COMPREHENSION_KINDS,
    DRAFT,
    PUBLISHED,
    CurriculumVersion,
    Mission,
    Unit,
)
from app.modules.library.models import LibraryItem
from app.modules.mission.runs import finished_task_ids
from app.modules.practice.words import stems


async def create_draft_from_mirror(session: AsyncSession, label: str, now: datetime) -> CurriculumVersion:
    tasks = (await session.scalars(select(TilmateTask).where(TilmateTask.retired_at.is_(None)))).all()
    if not tasks:
        raise AppError("content_empty", "The task mirror is empty; run the tilmate sync first", 409)
    plans = place_comprehension(
        build_draft([TaskRef(t.id, t.level, t.type_ord, t.theme) for t in tasks]),
        await _comprehension_items(session),
        await _theme_stems(session),
    )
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
            Mission(
                unit_id=unit.id,
                position=i,
                kind=m.kind,
                tilmate_task_id=m.task_id,
                library_source=m.kind if m.library_id else None,
                library_id=m.library_id,
            )
            for i, m in enumerate(plan.missions, start=1)
        )
    await session.commit()
    return version


def _item_text(item: LibraryItem) -> str:
    if item.source == "listening":
        return " ".join(str(line.get("text") or "") for line in item.payload.get("lines") or [])
    return str(item.payload.get("text_en") or "")


async def _comprehension_items(session: AsyncSession) -> list[ItemRef]:
    """Live listening clips and reading texts, with their words' stems."""
    rows = await session.scalars(
        select(LibraryItem).where(
            LibraryItem.source.in_(COMPREHENSION_KINDS), LibraryItem.retired_at.is_(None)
        )
    )
    return [
        ItemRef(item.source, item.id, item.level or "", frozenset(stems(_item_text(item))))
        for item in rows.all()
    ]


async def _theme_stems(session: AsyncSession) -> dict[tuple[str, str], frozenset[str]]:
    """Each theme's word stems per level, from the vocabulary (topic names are the task themes)."""
    rows = await session.scalars(
        select(LibraryItem).where(LibraryItem.source == "vocab_words", LibraryItem.retired_at.is_(None))
    )
    found: dict[tuple[str, str], set[str]] = {}
    for word in rows.all():
        payload = word.payload
        if payload.get("quizzable") is False or not payload.get("topic_name"):
            continue
        found.setdefault((word.level or "", str(payload["topic_name"])), set()).update(
            stems(str(payload.get("english") or ""))
        )
    return {key: frozenset(value) for key, value in found.items()}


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


_COMPREHENSION_TYPE_NAMES = {
    "listening": ("Тыңдау", "Аудирование"),
    "reading": ("Оқу", "Чтение"),
}


def _task_view(mission: Mission, task: TilmateTask, state: str) -> dict[str, Any]:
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


def _item_view(mission: Mission, item: LibraryItem, state: str) -> dict[str, Any]:
    payload = item.payload
    title_ru = str(payload.get("title_ru") or payload.get("title_en") or "")
    type_kk, type_ru = _COMPREHENSION_TYPE_NAMES[mission.kind]
    return {
        "id": str(mission.id),
        "task_id": None,
        "kind": mission.kind,
        "state": state,
        "source": item.source,
        "item_id": item.id,
        "title_en": str(payload.get("title_en") or ""),
        "title_kk": str(payload.get("title_kk") or title_ru),
        "title_ru": title_ru,
        "genre": payload.get("genre"),
        "n_questions": len(payload.get("questions") or []),
        "type_name_kk": type_kk,
        "type_name_ru": type_ru,
    }


@dataclass
class _Step:
    mission: Mission
    target: TilmateTask | LibraryItem
    finished: bool

    @property
    def retired(self) -> bool:
        return self.target.retired_at is not None

    def view(self, state: str) -> dict[str, Any]:
        if isinstance(self.target, TilmateTask):
            return _task_view(self.mission, self.target, state)
        return _item_view(self.mission, self.target, state)


@dataclass
class _UnitSteps:
    unit: Unit
    steps: list[_Step] = field(default_factory=list)

    @property
    def visible(self) -> list[_Step]:
        return [s for s in self.steps if not s.retired]

    def passed(self) -> bool:
        """The checkpoint is done (even if retired since), or it was retired and the last mission is done."""
        checkpoint = next((s for s in self.steps if s.mission.kind == "checkpoint"), None)
        if checkpoint is not None and checkpoint.finished:
            return True
        if checkpoint is not None and checkpoint.retired:
            # The last speaking mission stands in: a listening or reading mission never decides a unit.
            speaking = [s for s in self.visible if s.mission.kind not in COMPREHENSION_KINDS]
            return bool(speaking) and speaking[-1].finished
        return False


async def _level_steps(
    session: AsyncSession, version_id: int, level: str, user_id: uuid.UUID
) -> list[_UnitSteps]:
    rows = (
        await session.execute(
            select(Unit, Mission, TilmateTask, LibraryItem)
            .join(Mission, Mission.unit_id == Unit.id)
            .outerjoin(TilmateTask, TilmateTask.id == Mission.tilmate_task_id)
            .outerjoin(
                LibraryItem,
                (LibraryItem.source == Mission.library_source) & (LibraryItem.id == Mission.library_id),
            )
            .where(Unit.version_id == version_id, Unit.level == level)
            .order_by(Unit.position, Mission.position)
        )
    ).all()
    tasks_done = await finished_task_ids(session, user_id)
    items_done = await finished_item_ids(session, user_id)
    units: list[_UnitSteps] = []
    for unit, mission, task, item in rows:
        if not units or units[-1].unit.id != unit.id:
            units.append(_UnitSteps(unit))
        if task is not None:
            units[-1].steps.append(_Step(mission, task, task.id in tasks_done))
        elif item is not None:
            units[-1].steps.append(_Step(mission, item, (item.source, item.id) in items_done))
    return units


def _states(units: list[_UnitSteps]) -> dict[uuid.UUID, str]:
    """Missions open strictly in order. Listening and reading missions before the learner's furthest done
    mission stay `open` instead of becoming `now`: a new curriculum version that adds them never pulls a
    learner back."""
    unlocked: list[_UnitSteps] = []
    for steps in units:
        if unlocked and not unlocked[-1].passed():
            break
        unlocked.append(steps)
    open_steps = [s for u in unlocked for s in u.visible]
    furthest = max((i for i, s in enumerate(open_steps) if s.finished), default=-1)
    states: dict[uuid.UUID, str] = {}
    now_found = False
    for index, step in enumerate(open_steps):
        if step.finished:
            states[step.mission.id] = "done"
        elif not now_found and step.mission.kind in COMPREHENSION_KINDS and index < furthest:
            states[step.mission.id] = "open"
        elif not now_found:
            states[step.mission.id] = "now"
            now_found = True
        else:
            states[step.mission.id] = "locked"
    return states


async def path_for(session: AsyncSession, user_id: uuid.UUID, level: str) -> dict[str, Any]:
    version = await published_version(session)
    if version is None:
        return {"level": level, "version": None, "units": [], "next": None}
    units = await _level_steps(session, version.id, level, user_id)
    states = _states(units)
    views: list[dict[str, Any]] = []
    next_mission = None
    for steps in units:
        visible = steps.visible
        if not visible:
            continue
        view = _unit_view(steps.unit)
        for step in visible:
            state = states.get(step.mission.id) or ("done" if step.finished else "locked")
            item = step.view(state)
            next_mission = next_mission or (item if state == "now" else None)
            view["missions"].append(item)
            view["total"] += 1
            view["done"] += state == "done"
        view["passed"] = steps.passed()
        views.append(view)
    return {"level": level, "version": version.label, "units": views, "next": next_mission}


def _unit_view(unit: Unit) -> dict[str, Any]:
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
    }
