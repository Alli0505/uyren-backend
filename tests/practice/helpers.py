"""Seeds the library copy and learners for practice tests."""

import uuid
from typing import Any

from app.modules.library.models import LibraryItem
from app.modules.placement.service import set_level
from tests.assessment.helpers import signed_in
from tests.practice.fixtures import GAP_CHOICE

FORMATS = ("gap_choice", "judge", "en_to_ru", "ru_to_en", "type_form", "find_mistake")


def topic_row(topic_id: str, level: str, ord_: int = 1, category: str = "Verbs & tenses") -> dict[str, Any]:
    return {
        "topic_id": topic_id,
        "level": level,
        "level_ord": ["A1", "A2", "B1", "B2", "C1"].index(level) + 1,
        "topic_ord": ord_,
        "category": category,
        "topic_name_en": f"Topic {topic_id}",
        "topic_name_ru": f"Тема {topic_id}",
        "topic_name_kk": f"Тақырып {topic_id}",
    }


def item_row(
    topic_id: str, n: int, fmt: str = "gap_choice", difficulty: int = 1, **extra: Any
) -> dict[str, Any]:
    mode = {"type_form": "type", "find_mistake": "tap"}.get(fmt, "choice")
    return {
        **GAP_CHOICE,
        "id": f"{topic_id}-{fmt}-{n:04d}",
        "topic_id": topic_id,
        "format": fmt,
        "answer_mode": mode,
        "difficulty": difficulty,
        **extra,
    }


async def seed_topic(
    app,
    topic_id: str,
    level: str,
    items: list[dict[str, Any]] | None = None,
    ord_: int = 1,
    retired: set[str] | frozenset[str] = frozenset(),
) -> None:
    now = app.state.clock()
    rows = [
        LibraryItem(
            source="grammar_topics",
            id=topic_id,
            level=level,
            topic=None,
            payload=topic_row(topic_id, level, ord_),
            payload_hash="h",
            synced_at=now,
        )
    ]
    for item in items or []:
        rows.append(
            LibraryItem(
                source="grammar_items",
                id=item["id"],
                level=level,
                topic=topic_id,
                payload={**item, "level": level},
                payload_hash="h",
                synced_at=now,
                retired_at=now if item["id"] in retired else None,
            )
        )
    async with app.state.sessionmaker() as session:
        for row in rows:
            await session.merge(row)
        await session.commit()


def mixed_items(topic_id: str, count: int = 12) -> list[dict[str, Any]]:
    """`count` items cycling through the formats, difficulty 1–3."""
    return [item_row(topic_id, n, FORMATS[n % len(FORMATS)], difficulty=1 + n % 3) for n in range(count)]


async def learner_at(app, client, sender, level: str = "A2", phone: str = "+77015550101"):
    user_id, headers = await signed_in(client, sender, phone)
    async with app.state.sessionmaker() as session:
        await set_level(session, uuid.UUID(str(user_id)), level, "chosen", app.state.clock())
        await session.commit()
    return uuid.UUID(str(user_id)), headers


def word_row(
    word_id: str, english: str, theme: str = "Food & drink", level: str = "A2", **extra: Any
) -> dict:
    return {
        "id": word_id,
        "english": english,
        "russian": f"ru:{english}",
        "russian_plain": f"ru:{english}",
        "kazakh": f"kk:{english}",
        "level": level,
        "topic": "FD",
        "topic_name": theme,
        "quizzable": True,
        "ru_to_en_wrong": ["churn", "lock", "shove"],
        "kk_to_en_wrong": None,
        **extra,
    }


async def seed_words(app, rows: list[dict]) -> None:
    now = app.state.clock()
    async with app.state.sessionmaker() as session:
        for row in rows:
            await session.merge(
                LibraryItem(
                    source="vocab_words",
                    id=row["id"],
                    level=row["level"],
                    topic=row["topic"],
                    payload=row,
                    payload_hash="h",
                    synced_at=now,
                )
            )
        await session.commit()
