"""Listening clips and reading texts shaped like tilmate's (checked on the library copy, 2 Dec 2026)."""

from typing import Any

from app.modules.library.models import LibraryItem


def _choice(prompt: str, right: str, wrong: list[str], q_no: int, **extra: Any) -> dict[str, Any]:
    return {
        "q_no": q_no,
        "type": "detail",
        "prompt": prompt,
        "answer": right,
        "options": [
            {"text": right, "is_correct": True, "explanation_ru": f"Верно: {right}."},
            *({"text": w, "is_correct": False, "explanation_ru": f"Нет: {w}."} for w in wrong),
        ],
        "explanation_ru": f"Ответ: {right}.",
        "type_title_ru": "Что прозвучало?",
        **extra,
    }


def listening_row(
    item_id: str = "L-A1-01", level: str = "A1", text: str = "Can you buy some apples?"
) -> dict:
    return {
        "id": item_id,
        "level": level,
        "genre": "phone_call",
        "title_en": f"Title {item_id}",
        "title_ru": f"Заголовок {item_id}",
        "audio_url": f"https://api.tilmate.kz/media/listening/{item_id}.m4a?v=1",
        "lines": [
            {"n": 1, "name": "Grandma", "text": "Hello! Where are you?", "start_ms": 300, "end_ms": 2600},
            {"n": 2, "name": "Aruzhan", "text": text, "start_ms": 3300, "end_ms": 7400},
        ],
        "key_words": {"bazaar": "базар"},
        "questions": [
            _choice(
                "Where is Aruzhan?",
                "on the bus",
                ["at home", "at school"],
                1,
                evidence="on the bus",
                evidence_line=2,
            ),
            _choice(
                "What does Grandma want?", "apples", ["pears", "bread"], 2, evidence=text, evidence_line=2
            ),
            _choice("Who calls?", "Grandma", ["Mum", "Dad"], 3, evidence="Hello!", evidence_line=1),
        ],
    }


def reading_row(
    item_id: str = "R-A2-01", level: str = "A2", text: str = "Nick got up late, so he ran."
) -> dict:
    return {
        "id": item_id,
        "level": level,
        "kind": "pleasure",
        "genre": "story",
        "title_en": f"Title {item_id}",
        "title_ru": f"Заголовок {item_id}",
        "title_kk": None,
        "instruction": None,
        "text_en": text,
        "texts": None,
        "gloss": {},
        "questions": [
            _choice(
                "Why did Nick run?",
                "He got up late.",
                ["It rained.", "The bus left."],
                1,
                evidence="got up late",
                ev_start=5,
                ev_end=16,
                type_title_kk="Мәтінде не айтылған?",
            ),
            {
                "q_no": 2,
                "type": "gap",
                "prompt": "We're at the park, ___ we?",
                "answer": "aren't",
                "answer_mode": "type",
                "accepted": ["aren't"],
                "options": [],
                "evidence": "aren't we",
                "ev_start": 0,
                "ev_end": 4,
                "explanation_ru": "Разделительный вопрос.",
                "type_title_ru": "Вставь слово",
            },
        ],
    }


async def seed_items(app, source: str, rows: list[dict]) -> None:
    now = app.state.clock()
    async with app.state.sessionmaker() as session:
        for row in rows:
            await session.merge(
                LibraryItem(
                    source=source,
                    id=row["id"],
                    level=row["level"],
                    topic=None,
                    payload=row,
                    payload_hash=f"h-{row['id']}",
                    synced_at=now,
                )
            )
        await session.commit()
