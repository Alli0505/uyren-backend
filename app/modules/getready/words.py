"""The words Get ready shows for a task (docs/get-ready-v1.md): up to ten from the task's theme, the card's
own words first."""

import hashlib
import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.content.models import TilmateTask
from app.modules.library.models import LibraryItem
from app.modules.practice.models import LearnerWord
from app.modules.practice.words import stems

MAX_WORDS = 10  # owner, 15 Dec 2026; was 6
LEVELS = ("A1", "A2", "B1", "B2", "C1")


@dataclass(frozen=True)
class ReadyWord:
    id: str
    english: str
    meaning_kk: str
    meaning_ru: str


def _card_text(payload: dict[str, Any]) -> str:
    parts = [payload.get("situation_en"), *(payload.get("card_en") or []), *(payload.get("points_en") or [])]
    return " ".join(p for p in parts if isinstance(p, str))


def _card_position(card: list[str], english: str) -> int | None:
    """Where the word (or phrase) first appears among the card's stems."""
    phrase = stems(english)
    if not phrase:
        return None
    size = len(phrase)
    for i in range(len(card) - size + 1):
        if card[i : i + size] == phrase:
            return i
    return None


def _seeded(task_id: str, word_id: str) -> str:
    return hashlib.sha1(f"{task_id}:{word_id}".encode(), usedforsecurity=False).hexdigest()


def _ready_word(item: LibraryItem) -> ReadyWord:
    p = item.payload
    return ReadyWord(
        id=item.id,
        english=str(p.get("english") or ""),
        meaning_kk=str(p.get("kazakh") or ""),
        meaning_ru=str(p.get("russian_plain") or p.get("russian") or ""),
    )


def _ordered(items: list[LibraryItem], card: list[str], task_id: str) -> list[LibraryItem]:
    """Card words in card order, then core words, then the rest; ties in a stable per-task order."""

    def key(item: LibraryItem) -> tuple[int, int, str]:
        position = _card_position(card, str(item.payload.get("english") or ""))
        if position is not None:
            return (0, position, "")
        return (1 if item.payload.get("core") else 2, 0, _seeded(task_id, item.id))

    return sorted(items, key=key)


async def _theme_words(session: AsyncSession, theme: str, level: str) -> list[LibraryItem]:
    rows = await session.scalars(
        select(LibraryItem).where(
            LibraryItem.source == "vocab_words",
            LibraryItem.retired_at.is_(None),
            LibraryItem.level == level,
            LibraryItem.payload["topic_name"].astext == theme,
        )
    )
    # A word without wrong options cannot come back in the review (as for report words).
    return [item for item in rows.all() if item.payload.get("quizzable") is not False]


async def _known(session: AsyncSession, user_id: uuid.UUID) -> set[str]:
    rows = await session.scalars(
        select(LearnerWord.word_id).where(LearnerWord.user_id == user_id, LearnerWord.known_at.is_not(None))
    )
    return set(rows.all())


async def pick_words(session: AsyncSession, task: TilmateTask, user_id: uuid.UUID) -> list[ReadyWord]:
    """Up to ten theme words at the task's level, then one level below, skipping words the learner knows."""
    if task.level not in LEVELS:
        return []
    card = stems(_card_text(task.payload))
    known = await _known(session, user_id)
    index = LEVELS.index(task.level)
    picked: list[ReadyWord] = []
    seen: set[str] = set()
    # One English word once: "friend"/"friends", or a word with several senses ("light" has seven).
    shown: set[str] = set()
    for level in LEVELS[max(index - 1, 0) : index + 1][::-1]:
        for item in _ordered(await _theme_words(session, task.theme, level), card, task.id):
            form = " ".join(stems(str(item.payload.get("english") or "")))
            if item.id in known or item.id in seen or form in shown:
                continue
            seen.add(item.id)
            shown.add(form)
            picked.append(_ready_word(item))
            if len(picked) == MAX_WORDS:
                return picked
    return picked
