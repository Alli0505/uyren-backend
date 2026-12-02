"""Builds a draft curriculum from the tilmate task mirror. Pure and deterministic: same input, same plan."""

from collections import defaultdict
from dataclasses import dataclass, replace

from app.modules.curriculum.themes import MIXED, can_do, theme_rank, titles

LEVELS = ("A1", "A2", "B1", "B2", "C1")
MIN_THEME_UNIT = 5
MAX_MIXED_UNIT = 8
# Where a unit's listening and reading missions go (docs/listening-reading-v1.md): 3rd and 6th,
# never after the checkpoint.
LISTENING_AT = 3
READING_AT = 6


@dataclass(frozen=True)
class TaskRef:
    task_id: str
    level: str
    type_ord: int
    theme: str


@dataclass(frozen=True)
class MissionPlan:
    task_id: str | None
    type_ord: int
    kind: str  # "task" | "checkpoint" | "listening" | "reading" | "writing"
    library_id: str | None = None
    writing_id: str | None = None


@dataclass(frozen=True)
class ItemRef:
    """A library clip or text, with the stems of its words (for theme fit)."""

    source: str  # "listening" | "reading" | "writing"
    item_id: str
    level: str
    stems: frozenset[str]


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
    # The themes of the unit's tasks: one for a themed unit, several for a mixed one.
    themes: tuple[str, ...] = ()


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
    themes = tuple(sorted({t.theme for t in tasks}))
    return UnitPlan(level, order, theme, title_kk, title_ru, can_kk, can_ru, _missions(tasks), themes)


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


def _best(items: list[ItemRef], unit_stems: frozenset[str]) -> ItemRef | None:
    """The best theme fit; ties and zero fits go to the smallest id."""
    return min(items, key=lambda i: (-len(i.stems & unit_stems), i.item_id), default=None)


def _insert(missions: tuple[MissionPlan, ...], mission: MissionPlan, at: int) -> tuple[MissionPlan, ...]:
    """Puts `mission` at 1-based position `at`, but never after the checkpoint (always last)."""
    index = min(at - 1, len(missions) - 1)
    return (*missions[:index], mission, *missions[index:])


def place_comprehension(
    units: list[UnitPlan], items: list[ItemRef], theme_stems: dict[tuple[str, str], frozenset[str]]
) -> list[UnitPlan]:
    """Gives every unit one listening and one reading mission: the unused clip and text of its level that best
    fit its theme, at positions 3 and 6. A level that runs out leaves later units without one."""
    unused: dict[tuple[str, str], list[ItemRef]] = defaultdict(list)
    for ref in items:
        unused[(ref.level, ref.source)].append(ref)
    placed: list[UnitPlan] = []
    for unit in units:
        unit_stems = frozenset().union(*(theme_stems.get((unit.level, t), frozenset()) for t in unit.themes))
        missions = unit.missions
        for source, at in (("listening", LISTENING_AT), ("reading", READING_AT)):
            pool = unused[(unit.level, source)]
            best = _best(pool, unit_stems)
            if best is None or not missions:
                continue
            pool.remove(best)
            missions = _insert(missions, MissionPlan(None, 0, source, best.item_id), at)
        placed.append(replace(unit, missions=missions))
    return placed


def place_writing(
    units: list[UnitPlan], tasks: list[ItemRef], theme_stems: dict[tuple[str, str], frozenset[str]]
) -> list[UnitPlan]:
    """Gives every unit one writing mission just before its checkpoint: the unused writing task of its level
    that best fits its theme (docs/writing-v1.md). A level that runs out leaves later units without one."""
    unused: dict[str, list[ItemRef]] = defaultdict(list)
    for ref in tasks:
        unused[ref.level].append(ref)
    placed: list[UnitPlan] = []
    for unit in units:
        unit_stems = frozenset().union(*(theme_stems.get((unit.level, t), frozenset()) for t in unit.themes))
        best = _best(unused[unit.level], unit_stems)
        if best is None or not unit.missions:
            placed.append(unit)
            continue
        unused[unit.level].remove(best)
        mission = MissionPlan(None, 0, "writing", writing_id=best.item_id)
        placed.append(replace(unit, missions=_insert(unit.missions, mission, len(unit.missions))))
    return placed
