"""`/v1/topics`: free talk topics for the learner's level. A topic's `id` starts a free run on the mission
socket (`docs/mission-ws-v1.md`)."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.core.deps import SessionDep, SettingsDep
from app.core.errors import AppError, envelope
from app.core.ratelimit import MINUTE_S
from app.modules.content.models import TilmateTask
from app.modules.identity.deps import CurrentUser, own_read_bucket
from app.modules.mission.catalog import is_task_id
from app.modules.placement.service import stored_level
from app.modules.topics.service import random_topics, themes

router = APIRouter(prefix="/v1/topics", tags=["topics"])

DEFAULT_LEVEL = "A1"
DEFAULT_COUNT, MAX_COUNT = 5, 10
MAX_EXCLUDED = 50
_LONGEST_TASK_ID = len("S-A1-AB-001")
_EXCLUDE_MAX_CHARS = MAX_EXCLUDED * (_LONGEST_TASK_ID + 1)
_THEME_MAX_CHARS = TilmateTask.theme.type.length


def excluded_ids(
    exclude: Annotated[str | None, Query(max_length=_EXCLUDE_MAX_CHARS)] = None,
) -> tuple[str, ...]:
    """`exclude=S-A1-PL-01,S-A1-PL-02`: task ids separated by commas, nothing else."""
    if not exclude:
        return ()
    ids = tuple(dict.fromkeys(exclude.split(",")))
    if len(ids) > MAX_EXCLUDED:
        raise AppError("validation_error", f"exclude: at most {MAX_EXCLUDED} task ids", 422)
    if not all(is_task_id(task_id) for task_id in ids):
        raise AppError("validation_error", "exclude: every item must be a task id like S-A1-PL-01", 422)
    return ids


@router.get("/random", dependencies=own_read_bucket("topics", "topics_per_user_per_minute", MINUTE_S))
async def get_random_topics(
    user: CurrentUser,
    session: SessionDep,
    settings: SettingsDep,
    exclude: Annotated[tuple[str, ...], Depends(excluded_ids)],
    count: Annotated[int, Query(ge=1, le=MAX_COUNT)] = DEFAULT_COUNT,
    theme: Annotated[str | None, Query(max_length=_THEME_MAX_CHARS)] = None,
) -> dict:
    level = await stored_level(session, user.id) or DEFAULT_LEVEL
    topics = await random_topics(
        session, level, count, not settings.tilmate_published_only, theme=theme, exclude=exclude
    )
    return envelope({"level": level, "topics": topics})


@router.get("/themes")
async def get_themes(user: CurrentUser, session: SessionDep, settings: SettingsDep) -> dict:
    level = await stored_level(session, user.id) or DEFAULT_LEVEL
    return envelope(
        {"level": level, "themes": await themes(session, level, not settings.tilmate_published_only)}
    )
