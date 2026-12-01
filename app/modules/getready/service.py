"""Get ready in the mission view, and keeping its words (docs/get-ready-v1.md)."""

import uuid
from dataclasses import asdict
from datetime import datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.content.models import TilmateTask
from app.modules.getready.starters import starters_for
from app.modules.getready.words import pick_words
from app.modules.mission.script import MissionScript
from app.modules.practice.words import FIRST_WORD_REVIEW, add_word

MAX_KEEP_IDS = 12
SOURCE = "get_ready"


async def get_ready_view(
    session: AsyncSession, script: MissionScript, user_id: uuid.UUID
) -> dict[str, Any] | None:
    """Starters for the task's type and level, and its words; None when there is neither."""
    task = await session.get(TilmateTask, script.task_id)
    if task is None:
        return None
    starters = [asdict(s) for s in starters_for(task.type, task.level)]
    words = [asdict(w) for w in await pick_words(session, task, user_id)]
    if not starters and not words:
        return None
    return {"starters": starters, "words": words}


async def keep_words(
    session: AsyncSession, script: MissionScript, user_id: uuid.UUID, word_ids: list[str], now: datetime
) -> int:
    """This task's Get ready words among `word_ids` join the list; returns how many were new."""
    task = await session.get(TilmateTask, script.task_id)
    if task is None:
        return 0
    wanted = set(word_ids)
    added = 0
    for word in await pick_words(session, task, user_id):
        if word.id in wanted and await add_word(
            session, user_id, word.id, SOURCE, now, now + FIRST_WORD_REVIEW
        ):
            added += 1
    return added
