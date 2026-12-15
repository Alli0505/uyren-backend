"""Creating and publishing curriculum versions, and computing a learner's path through a level."""

import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.modules.assessment.latest import latest_graded_run_ids
from app.modules.comprehension.models import ComprehensionRun
from app.modules.comprehension.runs import first_answered_at, latest_runs, result_view
from app.modules.content.models import TilmateTask
from app.modules.content.writing_models import WritingTask
from app.modules.curriculum.access import SetAccess, next_midnight, same_day, set_lock
from app.modules.curriculum.builder import LEVELS
from app.modules.curriculum.models import (
    ARCHIVED,
    COMPREHENSION_KINDS,
    DRAFT,
    PUBLISHED,
    WRITING,
    CurriculumVersion,
    Mission,
    Unit,
)
from app.modules.curriculum.sets import SetItem, build_sets
from app.modules.curriculum.themes import can_do_en
from app.modules.library.models import LibraryItem
from app.modules.mission.runs import first_finished_at
from app.modules.practice.words import stems
from app.modules.writing.report import MAX_TOTAL as WRITING_MAX_TOTAL
from app.modules.writing.runs import best_totals, first_graded_at, latest_graded_attempt_ids


async def create_draft_from_mirror(session: AsyncSession, label: str, now: datetime) -> CurriculumVersion:
    """A draft whose units are daily sets (docs/daily-sets-v1.md): one per live clip of each level."""
    items = await _set_items(session)
    if not any(item.kind == "listening" for item in items):
        raise AppError("content_empty", "There are no listening clips; run the library sync first", 409)
    theme_stems = await _theme_stems(session)
    plans = [
        plan
        for level in LEVELS
        for plan in build_sets(
            level, items, {theme: stems for (lv, theme), stems in theme_stems.items() if lv == level}
        )
    ]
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
                writing_task_id=m.writing_id,
            )
            for i, m in enumerate(plan.missions, start=1)
        )
    await session.commit()
    return version


def _item_text(item: LibraryItem) -> str:
    if item.source == "listening":
        return " ".join(str(line.get("text") or "") for line in item.payload.get("lines") or [])
    return str(item.payload.get("text_en") or "")


def _task_text(task: TilmateTask) -> str:
    payload = task.payload
    parts = [payload.get("title_en"), payload.get("situation_en"), *(payload.get("points_en") or [])]
    return " ".join(str(p) for p in parts if p)


def _writing_text(task: WritingTask) -> str:
    payload = task.payload
    parts = [payload.get("title_en"), payload.get("prompt_en"), *(payload.get("points_en") or [])]
    parts += payload.get("phrases") or []
    return " ".join(str(p) for p in parts if p)


async def _set_items(session: AsyncSession) -> list[SetItem]:
    """Every live clip, text, speaking task and writing task, with its words' stems."""
    library = await session.scalars(
        select(LibraryItem).where(
            LibraryItem.source.in_(COMPREHENSION_KINDS), LibraryItem.retired_at.is_(None)
        )
    )
    items = [
        SetItem(
            item.source,
            item.id,
            item.level or "",
            str(item.payload.get("genre") or ""),
            frozenset(stems(_item_text(item))),
            title=str(item.payload.get("title_en") or ""),
        )
        for item in library.all()
    ]
    tasks = await session.scalars(select(TilmateTask).where(TilmateTask.retired_at.is_(None)))
    items += [
        SetItem(
            "task",
            t.id,
            t.level,
            str(t.type_ord),
            frozenset(stems(_task_text(t))),
            t.theme,
            type_ord=t.type_ord,
        )
        for t in tasks.all()
    ]
    texts = await session.scalars(select(WritingTask).where(WritingTask.retired_at.is_(None)))
    items += [
        SetItem(WRITING, t.id, t.level, t.type, frozenset(stems(_writing_text(t)))) for t in texts.all()
    ]
    return items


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


# (kk, ru, en)
_COMPREHENSION_TYPE_NAMES = {
    "listening": ("Тыңдау", "Аудирование", "Listening"),
    "reading": ("Оқу", "Чтение", "Reading"),
}


def _task_view(
    mission: Mission, task: TilmateTask, state: str, last_run_id: uuid.UUID | None
) -> dict[str, Any]:
    payload = task.payload
    return {
        "id": str(mission.id),
        "task_id": task.id,
        "kind": mission.kind,
        "state": state,
        "title_en": payload["title_en"],
        "type_name_kk": payload.get("type_name_kk"),
        "type_name_ru": payload.get("type_name_ru"),
        "type_name_en": payload.get("type_name_en"),
        # The latest run with a finished report (`GET /v1/runs/{id}/report`); null before any.
        "last_run_id": str(last_run_id) if last_run_id else None,
    }


_WRITING_TYPE_NAMES = ("Жазу", "Письмо", "Writing")  # (kk, ru, en)


def _writing_view(
    mission: Mission, task: WritingTask, state: str, best: float | None, last_attempt_id: uuid.UUID | None
) -> dict[str, Any]:
    payload = task.payload
    return {
        "id": str(mission.id),
        "task_id": None,
        "kind": mission.kind,
        "state": state,
        "writing_task_id": task.id,
        "title_en": str(payload.get("title_en") or ""),
        "text_type_kk": payload.get("type_kk"),
        "text_type_ru": payload.get("type_ru"),
        "text_type_en": payload.get("type_en"),
        "type_name_kk": _WRITING_TYPE_NAMES[0],
        "type_name_ru": _WRITING_TYPE_NAMES[1],
        "type_name_en": _WRITING_TYPE_NAMES[2],
        "words_min": payload.get("words_min"),
        "words_max": payload.get("words_max"),
        "best_total": best,
        "max_total": float(WRITING_MAX_TOTAL),  # what `best_total` is out of (10: 2.5 a criterion)
        # The latest graded text (`GET /v1/writing/attempts/{id}`); null before any.
        "last_attempt_id": str(last_attempt_id) if last_attempt_id else None,
    }


def _item_view(
    mission: Mission, item: LibraryItem, state: str, last: ComprehensionRun | None
) -> dict[str, Any]:
    payload = item.payload
    title_ru = str(payload.get("title_ru") or payload.get("title_en") or "")
    type_kk, type_ru, type_en = _COMPREHENSION_TYPE_NAMES[mission.kind]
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
        "duration_ms": payload.get("duration_ms"),
        "type_name_kk": type_kk,
        "type_name_ru": type_ru,
        "type_name_en": type_en,
        "last_result": result_view(last, item.payload_hash) if last else None,
    }


@dataclass
class _Step:
    mission: Mission
    target: TilmateTask | LibraryItem | WritingTask
    finished: bool
    best: float | None = None  # a writing mission's best graded total
    # The latest finished result: a graded run's id (speaking), a run (listening, reading), a graded text's
    # id (writing).
    last: Any = None
    done_at: datetime | None = None  # when it was first done

    @property
    def retired(self) -> bool:
        return self.target.retired_at is not None

    def view(self, state: str) -> dict[str, Any]:
        if isinstance(self.target, TilmateTask):
            return _task_view(self.mission, self.target, state, self.last)
        if isinstance(self.target, WritingTask):
            return _writing_view(self.mission, self.target, state, self.best, self.last)
        return _item_view(self.mission, self.target, state, self.last)


@dataclass
class _UnitSteps:
    unit: Unit
    steps: list[_Step] = field(default_factory=list)

    @property
    def visible(self) -> list[_Step]:
        return [s for s in self.steps if not s.retired]

    def passed(self) -> bool:
        """Every mission of the set is done (docs/daily-sets-v1.md); retired ones are left out."""
        return all(step.finished for step in self.visible)

    @property
    def has_done(self) -> bool:
        return any(step.finished for step in self.visible)

    def passed_at(self) -> datetime | None:
        """When the set was passed: its last mission's first done time."""
        if not self.visible or not self.passed():
            return None
        times = [step.done_at for step in self.visible if step.done_at is not None]
        return max(times) if times else None


@dataclass
class _Done:
    """When the learner first did each task, clip, text and writing task (one query per kind)."""

    tasks: dict[str, datetime]
    items: dict[tuple[str, str], datetime]
    texts: dict[str, datetime]

    def any_on(self, now: datetime) -> bool:
        """Something was first done on `now`'s day: only then can a set have been passed today."""
        times = (*self.tasks.values(), *self.items.values(), *self.texts.values())
        return any(same_day(at, now) for at in times)

    @classmethod
    async def load(cls, session: AsyncSession, user_id: uuid.UUID) -> "_Done":
        return cls(
            await first_finished_at(session, user_id),
            await first_answered_at(session, user_id),
            await first_graded_at(session, user_id),
        )


async def _level_steps(
    session: AsyncSession,
    version_id: int,
    level: str | None,
    user_id: uuid.UUID,
    writing: bool,
    done: _Done,
    details: bool = True,
) -> list[_UnitSteps]:
    """The sets of `level` (every level when None) with their missions. `details`: also the latest results."""
    query = (
        select(Unit, Mission, TilmateTask, LibraryItem, WritingTask)
        .join(Mission, Mission.unit_id == Unit.id)
        .outerjoin(TilmateTask, TilmateTask.id == Mission.tilmate_task_id)
        .outerjoin(
            LibraryItem,
            (LibraryItem.source == Mission.library_source) & (LibraryItem.id == Mission.library_id),
        )
        .outerjoin(WritingTask, WritingTask.id == Mission.writing_task_id)
        .where(Unit.version_id == version_id)
        .order_by(Unit.level, Unit.position, Mission.position)
    )
    if level is not None:
        query = query.where(Unit.level == level)
    if not writing:  # an app build that cannot open writing missions never sees them
        query = query.where(Mission.kind != WRITING)
    rows = (await session.execute(query)).all()
    written = await best_totals(session, user_id) if writing and details else {}
    # One query per kind, whatever the number of missions.
    last_runs = await latest_graded_run_ids(session, user_id) if details else {}
    last_answers = await latest_runs(session, user_id) if details else {}
    last_texts = await latest_graded_attempt_ids(session, user_id) if writing and details else {}
    units: list[_UnitSteps] = []
    for unit, mission, task, item, text_task in rows:
        if not units or units[-1].unit.id != unit.id:
            units.append(_UnitSteps(unit))
        if task is not None:
            at = done.tasks.get(task.id)
            last = last_runs.get(task.id) if at else None
            units[-1].steps.append(_Step(mission, task, at is not None, last=last, done_at=at))
        elif item is not None:
            key = (item.source, item.id)
            at = done.items.get(key)
            units[-1].steps.append(
                _Step(mission, item, at is not None, last=last_answers.get(key), done_at=at)
            )
        elif text_task is not None:
            at = done.texts.get(text_task.id)
            units[-1].steps.append(
                _Step(
                    mission,
                    text_task,
                    at is not None,
                    written.get(text_task.id),
                    last_texts.get(text_task.id),
                    done_at=at,
                )
            )
    return units


def _unlocked(units: list[_UnitSteps], everything: bool = False) -> list[_UnitSteps]:
    """Sets open in order, each once the one before is passed; every set up to the furthest one holding a done
    mission is open too, so a rebuilt curriculum never pulls a learner back. With `everything` (VIP) every set
    is open."""
    if everything:
        return list(units)
    furthest = max((i for i, steps in enumerate(units) if steps.has_done), default=-1)
    unlocked: list[_UnitSteps] = []
    for index, steps in enumerate(units):
        if index > 0 and index > furthest and not units[index - 1].passed():
            break
        unlocked.append(steps)
    return unlocked


def _states(unlocked: list[_UnitSteps], any_order: bool = False) -> dict[uuid.UUID, str]:
    """Missions go strictly in order (docs/daily-sets-v1.md): the first one not done is `now`, every other
    one not done waits (`locked`) until its turn, done ones stay `done` wherever a rebuilt curriculum put
    them. With `any_order` (VIP) the ones after `now` are `open`: they may be started at once. Every mission
    counts toward moving up."""
    ahead = "open" if any_order else "locked"
    states: dict[uuid.UUID, str] = {}
    now_found = False
    for step in (s for u in unlocked for s in u.visible):
        if step.finished:
            states[step.mission.id] = "done"
        elif not now_found:
            states[step.mission.id] = "now"
            now_found = True
        else:
            states[step.mission.id] = ahead
    return states


def _rounds(steps: list[_Step]) -> dict[uuid.UUID, int | None]:
    """The round of each mission: the k-th reading, speaking or writing mission of a set is in round k; the
    listening story opens the set and has none."""
    seen: dict[str, int] = {}
    rounds: dict[uuid.UUID, int | None] = {}
    for step in steps:
        kind = "task" if step.mission.kind == "checkpoint" else step.mission.kind
        if kind == "listening":
            rounds[step.mission.id] = None
            continue
        seen[kind] = seen.get(kind, 0) + 1
        rounds[step.mission.id] = seen[kind]
    return rounds


async def _passed_today(
    session: AsyncSession, version_id: int, user_id: uuid.UUID, done: _Done, now: datetime
) -> bool:
    """The learner passed a set today, at any level: a new set waits for tomorrow."""
    units = await _level_steps(session, version_id, None, user_id, writing=True, done=done, details=False)
    return any((at := steps.passed_at()) is not None and same_day(at, now) for steps in units)


async def path_for(
    session: AsyncSession,
    user_id: uuid.UUID,
    level: str,
    writing: bool = False,
    access: SetAccess | None = None,
    details: bool = True,
) -> dict[str, Any]:
    """`writing`: the app can open writing missions (it sends `X-Uyren-Kinds: writing`); else they are left
    out entirely, so an older build never meets a mission it cannot open. `access`: the learner's plan, for
    each set's `lock`; without it no set is locked (moving up and progress count what is done). `details`:
    each mission's latest result (the set gate, which only needs states and locks, leaves them out)."""
    version = await published_version(session)
    if version is None:
        return {"level": level, "version": None, "units": [], "next": None, "done": 0, "total": 0}
    done = await _Done.load(session, user_id)
    units = await _level_steps(session, version.id, level, user_id, writing, done, details)
    vip = access is not None and access.vip
    unlocked = _unlocked(units, everything=vip)
    open_ids = {steps.unit.id for steps in unlocked}
    locks = await _locks(session, version.id, user_id, done, units, open_ids, access)
    states = _states([steps for steps in unlocked if locks.get(steps.unit.id) is None], any_order=vip)
    views: list[dict[str, Any]] = []
    next_mission = None
    for steps in units:
        visible = steps.visible
        if not visible:
            continue
        view = _unit_view(steps.unit)
        rounds = _rounds(visible)
        for step in visible:
            state = states.get(step.mission.id) or ("done" if step.finished else "locked")
            done_at = step.done_at.isoformat() if step.done_at else None
            item = {**step.view(state), "round": rounds[step.mission.id], "done_at": done_at}
            next_mission = next_mission or (item if state == "now" else None)
            view["missions"].append(item)
            view["total"] += 1
            view["done"] += state == "done"
        lock = locks.get(steps.unit.id)
        view["passed"] = steps.passed()
        view["open"] = steps.unit.id in open_ids
        view["lock"] = lock
        view["opens_at"] = next_midnight(access.now).isoformat() if access and lock == "tomorrow" else None
        views.append(view)
    return {
        "level": level,
        "version": version.label,
        "units": views,
        "next": next_mission,
        "done": sum(v["done"] for v in views),
        "total": sum(v["total"] for v in views),
    }


async def _locks(
    session: AsyncSession,
    version_id: int,
    user_id: uuid.UUID,
    done: _Done,
    units: list[_UnitSteps],
    open_ids: set[uuid.UUID],
    access: SetAccess | None,
) -> dict[uuid.UUID, str | None]:
    if access is None or access.vip:
        return {}
    passed_today = any((at := s.passed_at()) is not None and same_day(at, access.now) for s in units)
    # A set can only have been passed today if one of its missions was first done today.
    if not passed_today and access.plus and done.any_on(access.now):
        passed_today = await _passed_today(session, version_id, user_id, done, access.now)
    return {
        steps.unit.id: set_lock(
            steps.unit.position, steps.has_done, steps.unit.id in open_ids, access, passed_today
        )
        for steps in units
    }


def _unit_view(unit: Unit) -> dict[str, Any]:
    return {
        "id": str(unit.id),
        "position": unit.position,
        "theme": unit.theme,
        "title_kk": unit.title_kk,
        "title_ru": unit.title_ru,
        "title_en": unit.theme,  # themes are named in English
        "can_do_kk": unit.can_do_kk,
        "can_do_ru": unit.can_do_ru,
        "can_do_en": can_do_en(unit.theme),
        "missions": [],
        "done": 0,
        "total": 0,
    }
