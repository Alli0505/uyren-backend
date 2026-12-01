"""Hand-written sentence starters per tilmate task type and level (`starters.json`)."""

import json
from dataclasses import dataclass
from functools import cache
from importlib import resources


@dataclass(frozen=True)
class Starter:
    en: str
    kk: str
    ru: str


@cache
def _all() -> dict[tuple[str, str], tuple[Starter, ...]]:
    raw = json.loads(resources.files(__package__).joinpath("starters.json").read_text("utf-8"))
    return {
        (task_type, level): tuple(Starter(s["en"], s["kk"], s["ru"]) for s in rows)
        for task_type, by_level in raw.items()
        for level, rows in by_level.items()
    }


def starters_for(task_type: str, level: str) -> tuple[Starter, ...]:
    """The starters for a task type at a level; none for a type or level without an entry."""
    return _all().get((task_type, level), ())
