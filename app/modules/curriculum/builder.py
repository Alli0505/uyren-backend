"""Builds a draft curriculum from the tilmate task mirror. Pure and deterministic: same input, same plan."""

from collections import defaultdict
from dataclasses import dataclass

from app.modules.curriculum.themes import MIXED, can_do, theme_rank, titles

LEVELS = ("A1", "A2", "B1", "B2", "C1")
MIN_THEME_UNIT = 5
MAX_MIXED_UNIT = 8


@dataclass(frozen=True)
class TaskRef:
    task_id: str
    level: str
    type_ord: int
    theme: str


@dataclass(frozen=True)
class MissionPlan:
    task_id: str
    type_ord: int
    kind: str  # "task" | "checkpoint"


@dataclass(frozen=True)
class UnitPlan:
    level: str
    order: int
    theme: str
    title_kk: str
    title_ru: str
    can_do_kk: str
    can_do_ru: str
    missions: tuple[MissionPlan, ...]


def _missions(tasks: list[TaskRef]) -> tuple[MissionPlan, ...]:
    ordered = sorted(tasks, key=lambda t: (t.type_ord, t.task_id))
    last = len(ordered) - 1
    return tuple(
        MissionPlan(t.task_id, t.type_ord, "checkpoint" if i == last else "task")
        for i, t in enumerate(ordered)
    )


def _unit(level: str, order: int, theme: str, tasks: list[TaskRef]) -> UnitPlan:
    title_kk, title_ru = titles(theme)
    can_kk, can_ru = can_do(theme)
    return UnitPlan(level, order, theme, title_kk, title_ru, can_kk, can_ru, _missions(tasks))


def _level_units(level: str, tasks: list[TaskRef]) -> list[UnitPlan]:
    by_theme: dict[str, list[TaskRef]] = defaultdict(list)
    for task in tasks:
        by_theme[task.theme].append(task)
    themed = sorted((t for t, ts in by_theme.items() if len(ts) >= MIN_THEME_UNIT), key=theme_rank)
    leftovers = sorted(
        (task for theme, ts in by_theme.items() if len(ts) < MIN_THEME_UNIT for task in ts),
        key=lambda t: (theme_rank(t.theme), t.type_ord, t.task_id),
    )
    groups = [(theme, by_theme[theme]) for theme in themed]
    groups += [(MIXED, leftovers[i : i + MAX_MIXED_UNIT]) for i in range(0, len(leftovers), MAX_MIXED_UNIT)]
    return [_unit(level, order, theme, ts) for order, (theme, ts) in enumerate(groups, start=1)]


def build_draft(tasks: list[TaskRef]) -> list[UnitPlan]:
    by_level: dict[str, list[TaskRef]] = defaultdict(list)
    for task in tasks:
        by_level[task.level].append(task)
    return [unit for level in LEVELS for unit in _level_units(level, by_level.get(level, []))]
