"""The plan of a curriculum version before it is written: units (daily sets, `sets.py`) and their missions."""

from dataclasses import dataclass

LEVELS = ("A1", "A2", "B1", "B2", "C1")


@dataclass(frozen=True)
class MissionPlan:
    task_id: str | None
    type_ord: int
    kind: str  # "task" | "checkpoint" | "listening" | "reading" | "writing"
    library_id: str | None = None
    writing_id: str | None = None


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
