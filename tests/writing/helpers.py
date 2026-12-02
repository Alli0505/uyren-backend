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


def new_attempt(user_id, task_id: str = "W-A1-01", text: str = "Hi Dias, sorry I am late.", **over: Any):
    import uuid as _uuid

    from app.modules.writing.models import QUEUED, WritingAttempt

    fields: dict[str, Any] = {
        "id": _uuid.uuid4(),
        "user_id": user_id,
        "task_id": task_id,
        "text": text,
        "lang": "ru",
        "pasted_chars": 0,
        "status": QUEUED,
        "word_count": 6,
        **over,
    }
    return WritingAttempt(**fields)


async def graded_attempt(
    app, user_id, task_id: str = "W-A1-01", total: float = 4.0, days_ago: int = 0, **over
):
    """A counted, graded text written `days_ago` days before the app clock."""
    from datetime import timedelta

    from app.modules.writing.models import GRADED

    when = app.state.clock() - timedelta(days=days_ago)
    fields: dict[str, Any] = {
        "status": GRADED,
        "total": total,
        "band": "almost",
        "counted_at": when,
        "created_at": when,
        "updated_at": when,
        "graded_at": when,
        **over,
    }
    attempt = new_attempt(user_id, task_id=task_id, **fields)
    async with app.state.sessionmaker() as session:
        session.add(attempt)
        await session.commit()
    return attempt.id
