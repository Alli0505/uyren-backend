"""Writing tasks shaped like tilmate's (guide §4.1), and the committed dev fixture."""

from datetime import datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.content.writing_models import WritingTask
from app.modules.content.writing_sync import load_fixture


def task_row(id: str = "W-A1-01", level: str = "A1", **over: Any) -> dict[str, Any]:
    row: dict[str, Any] = {
        "id": id,
        "level": level,
        "level_ord": 1,
        "type": "message",
        "type_ord": 1,
        "type_ru": "Сообщение",
        "type_kk": "Хабарлама",
        "title_en": f"Title {id}",
        "prompt_en": "You are late. Write a message to Dias.",
        "points_en": ["say sorry", "say why you are late", "say what time you can come"],
        "reader": "your friend Dias",
        "register": "informal",
        "conventions_en": ["Hi + name"],
        "words_min": 25,
        "words_max": 40,
        "summary_ru": "Сообщение",
        "summary_kk": "Хабарлама",
        "phrases": ["Sorry, I'm late."],
        "status": "draft",
    }
    return {**row, **over}


async def seed_writing(session: AsyncSession, now: datetime) -> list[WritingTask]:
    from sqlalchemy import select

    await load_fixture(session, now, published_only=False)
    return list((await session.scalars(select(WritingTask).order_by(WritingTask.id))).all())
