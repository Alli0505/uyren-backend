"""Free talk topics: tilmate tasks of one level that the mission catalog would start as a free run."""

from typing import Any

from sqlalchemy import ColumnElement, case, func, literal_column, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.content.models import TilmateTask
from app.modules.curriculum.models import PUBLISHED as PUBLISHED_VERSION
from app.modules.curriculum.models import CurriculumVersion, Mission, Unit
from app.modules.curriculum.themes import theme_rank, titles
from app.modules.mission.catalog import TASK_ID_PATTERN
from app.modules.mission.script import PLACEMENT_TASK_ID

PUBLISHED = "published"
# A character Python's `str.strip()` keeps, as a Postgres regex: a point is blank to the mission script
# exactly when it has none.
_NOT_BLANK = r"[^\s\u001c-\u001f\u0085\u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]"


def _has_talking_points() -> ColumnElement[bool]:
    """`points_en` is a list of strings with at least one that is not blank: what the mission script needs
    to have a point to talk about (the socket refuses a script with none, and cannot read anything else)."""
    stored = TilmateTask.payload["points_en"]
    points = case((func.jsonb_typeof(stored) == "array", stored), else_=literal_column("'[]'::jsonb"))
    point = func.jsonb_array_elements(points).column_valued("point")
    is_string = func.jsonb_typeof(point) == "string"
    is_spoken = point.op("#>>")(literal_column("'{}'::text[]")).op("~")(_NOT_BLANK)
    verdict = select(func.bool_and(is_string).op("AND")(func.bool_or(is_spoken)))
    return func.coalesce(verdict.scalar_subquery(), False)


def _startable(level: str, allow_drafts: bool) -> list[ColumnElement[bool]]:
    """The same rules as `mission.catalog.load_script` applies to a task id, as SQL."""
    rules = [
        TilmateTask.level == level,
        TilmateTask.retired_at.is_(None),
        TilmateTask.id != PLACEMENT_TASK_ID,
        TilmateTask.id.regexp_match(TASK_ID_PATTERN),
        _has_talking_points(),
    ]
    return rules if allow_drafts else [*rules, TilmateTask.status == PUBLISHED]


def _off_path() -> ColumnElement[bool]:
    """Not a mission of the published curriculum: path tasks are done on the path, in their set, so a free
    topic never opens a set early or counts twice (docs/daily-sets-v1.md)."""
    on_path = (
        select(Mission.tilmate_task_id)
        .join(Unit, Unit.id == Mission.unit_id)
        .join(CurriculumVersion, CurriculumVersion.id == Unit.version_id)
        .where(CurriculumVersion.status == PUBLISHED_VERSION, Mission.tilmate_task_id.is_not(None))
    )
    return TilmateTask.id.not_in(on_path)


def _text(payload: dict[str, Any], key: str) -> str:
    value = payload.get(key)
    return value if isinstance(value, str) else ""


def _topic(task: Any) -> dict[str, Any]:
    """The mirror holds whatever tilmate sent: anything of the wrong shape reads as empty, never an error."""
    payload = task.payload if isinstance(task.payload, dict) else {}
    points = payload.get("points_en")
    seconds = payload.get("speak_max_s")
    theme_kk, theme_ru = titles(task.theme)
    return {
        "id": task.id,
        "level": task.level,
        "theme": task.theme,
        "theme_kk": theme_kk,
        "theme_ru": theme_ru,
        "theme_en": task.theme,  # themes are named in English
        "title_en": task.title,
        "situation_en": _text(payload, "situation_en"),
        "type": task.type,
        "type_name_kk": _text(payload, "type_name_kk"),
        "type_name_ru": _text(payload, "type_name_ru"),
        "type_name_en": _text(payload, "type_name_en"),
        "points": sum(1 for goal in points if isinstance(goal, str) and goal.strip())
        if isinstance(points, list)
        else 0,
        "speak_max_s": seconds if isinstance(seconds, int) and not isinstance(seconds, bool) else None,
    }


async def random_topics(
    session: AsyncSession,
    level: str,
    count: int,
    allow_drafts: bool,
    theme: str | None = None,
    exclude: tuple[str, ...] = (),
) -> list[dict[str, Any]]:
    """Up to `count` distinct topics, shuffled by the database. Excluded ones come last, so they are used
    only when the rest cannot fill the draw."""
    rules = [*_startable(level, allow_drafts), _off_path()]
    if theme is not None:
        rules = [*rules, TilmateTask.theme == theme]
    shuffle = [func.random()]
    if exclude:
        shuffle = [TilmateTask.id.in_(exclude), *shuffle]  # false sorts first: fresh topics before seen ones
    rows = await session.execute(
        select(TilmateTask.id, TilmateTask.level, TilmateTask.theme, TilmateTask.title, TilmateTask.type)
        .add_columns(TilmateTask.payload)
        .where(*rules)
        .order_by(*shuffle)
        .limit(count)
    )
    return [_topic(row) for row in rows]


async def themes(session: AsyncSession, level: str, allow_drafts: bool) -> list[dict[str, Any]]:
    """Themes with at least one startable task, in the order a learner meets them."""
    rows = await session.execute(
        select(TilmateTask.theme, func.count())
        .where(*_startable(level, allow_drafts), _off_path())
        .group_by(TilmateTask.theme)
    )
    counts = {theme: count for theme, count in rows}
    return [
        {
            "theme": theme,
            "title_kk": titles(theme)[0],
            "title_ru": titles(theme)[1],
            "title_en": theme,
            "count": counts[theme],
        }
        for theme in sorted(counts, key=theme_rank)
    ]
