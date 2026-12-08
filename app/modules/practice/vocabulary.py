"""Vocabulary practice: a card session over the learner's word list and new words of their level
(docs/practice-v1.md, "Vocabulary practice"). No AI, no audio; never counted against the daily mission."""

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.library.models import LibraryItem
from app.modules.practice.exercises import normalise
from app.modules.practice.models import LearnerWord
from app.modules.practice.sets import learner_level
from app.modules.practice.words import FIRST_WORD_REVIEW, add_word, apply_review, due_word_count, stems
from app.modules.review.spacing import AGAIN_WAIT, Result

DEFAULT_SIZE = 10
MAX_SIZE = 20
DISTRACTORS = 3
SOURCE = "practice"
# Where tilmate keeps a word's wrong English options, best first: the three picked for it, then its pool.
_WRONG_KEYS = ("kk_to_en_wrong", "ru_to_en_wrong", "kk_to_en_pool", "ru_to_en_pool")
_MEANING_KEYS = ("russian_plain", "kazakh")
_EXAMPLE_KEYS = ("example_en", "example")  # tilmate's words have none today; shown once they do
Status = Literal["due", "seen", "new"]

_WORDS = LibraryItem.source == "vocab_words"
_QUIZZABLE = LibraryItem.payload["quizzable"].as_boolean().is_not(False)


class VocabularyAnswer(BaseModel):
    id: str = Field(min_length=1, max_length=48)  # the card's id (a tilmate word id)
    result: Result


def _text(value: object) -> str:
    return value if isinstance(value, str) else ""


def _form(english: str) -> str:
    """ "light" and "lights", or a word with several senses, are one card in a session."""
    return " ".join(stems(english)) or normalise(english)


def _mine(user_id: uuid.UUID) -> Any:
    return select(LearnerWord.word_id).where(LearnerWord.user_id == user_id)


def _new_words(user_id: uuid.UUID, level: str) -> Any:
    return (
        _WORDS,
        LibraryItem.retired_at.is_(None),
        LibraryItem.level == level,
        _QUIZZABLE,  # a word without wrong options cannot be a card
        LibraryItem.id.not_in(_mine(user_id)),
    )


async def counts(session: AsyncSession, user_id: uuid.UUID, level: str, now: datetime) -> dict[str, int]:
    """For the Practice tab: `due` now, `learned` (known), `total` on the learner's list, and how many words
    of their level are still new to them."""
    total, learned = (
        await session.execute(
            select(func.count(), func.count(LearnerWord.known_at)).where(LearnerWord.user_id == user_id)
        )
    ).one()
    new = await session.scalar(
        select(func.count()).select_from(LibraryItem).where(*_new_words(user_id, level))
    )
    return {
        "due": await due_word_count(session, user_id, now),
        "learned": learned,
        "total": total,
        "new_available": new or 0,
    }


async def _listed(
    session: AsyncSession, user_id: uuid.UUID, now: datetime, limit: int
) -> list[tuple[LibraryItem, Status]]:
    """The learner's own words that are not known yet, soonest review first (due, then not due yet)."""
    rows = (
        await session.execute(
            select(LearnerWord, LibraryItem)
            .join(LibraryItem, _WORDS & (LibraryItem.id == LearnerWord.word_id))
            .where(LearnerWord.user_id == user_id, LearnerWord.known_at.is_(None))
            .order_by(LearnerWord.next_review_at, LearnerWord.id)
            .limit(limit)
        )
    ).all()
    return [(item, "due" if word.next_review_at <= now else "seen") for word, item in rows]


async def _fresh(session: AsyncSession, user_id: uuid.UUID, level: str, limit: int) -> list[LibraryItem]:
    """Words of the level the learner has never met: core words first, then an order of their own that
    stays the same from one session to the next."""
    rows = await session.scalars(
        select(LibraryItem)
        .where(*_new_words(user_id, level))
        .order_by(
            LibraryItem.payload["core"].as_boolean().desc().nulls_last(),
            func.md5(func.concat(LibraryItem.id, str(user_id))),
        )
        .limit(limit)
    )
    return list(rows.all())


def _candidates(payload: dict[str, Any]) -> list[str]:
    """tilmate's wrong options for the word, best first, each once, never the answer itself."""
    answer = normalise(_text(payload.get("english")))
    seen = {answer}
    out: list[str] = []
    for key in _WRONG_KEYS:
        for word in payload.get(key) or []:
            if isinstance(word, str) and word.strip() and normalise(word) not in seen:
                seen.add(normalise(word))
                out.append(word.strip())
    return out


def _meanings(payload: dict[str, Any]) -> set[str]:
    return {normalise(_text(payload.get(key))) for key in _MEANING_KEYS} - {""}


async def _known_words(session: AsyncSession, words: set[str]) -> dict[str, list[LibraryItem]]:
    """The bank's rows for these English words (one query for the whole session)."""
    if not words:
        return {}
    rows = await session.scalars(
        select(LibraryItem).where(
            _WORDS,
            LibraryItem.retired_at.is_(None),
            func.lower(LibraryItem.payload["english"].astext).in_(words),
        )
    )
    found: dict[str, list[LibraryItem]] = {}
    for row in rows.all():
        found.setdefault(normalise(_text(row.payload.get("english"))), []).append(row)
    return found


def _distractors(item: LibraryItem, bank: dict[str, list[LibraryItem]], others: list[str]) -> list[str]:
    """Three wrong English words: never one the bank gives the answer's own meaning (a synonym), words of
    the answer's level first, otherwise in tilmate's order. `others` (the session's other words) fill a
    gap."""
    meanings = _meanings(item.payload)
    usable = [
        word
        for word in [*_candidates(item.payload), *others]
        if not any(meanings & _meanings(row.payload) for row in bank.get(normalise(word), []))
    ]
    usable = list(dict.fromkeys(usable))

    def other_level(word: str) -> bool:
        return not any(row.level == item.level for row in bank.get(normalise(word), []))

    return sorted(usable, key=other_level)[:DISTRACTORS]


def _card(item: LibraryItem, status: Status, distractors: list[str]) -> dict[str, Any]:
    payload = item.payload
    example = next((_text(payload.get(key)) for key in _EXAMPLE_KEYS if _text(payload.get(key))), None)
    return {
        "id": item.id,
        "english": _text(payload.get("english")),
        "meaning_kk": _text(payload.get("kazakh")),
        "meaning_ru": _text(payload.get("russian_plain")) or _text(payload.get("russian")),
        "example_en": example,
        "note_en": _text(payload.get("sense_note")) or None,  # which sense of the word is meant
        "distractors": distractors,
        "status": status,
    }


async def session_view(
    session: AsyncSession, user_id: uuid.UUID, limit: int, now: datetime
) -> dict[str, Any]:
    level = await learner_level(session, user_id)
    picked: list[tuple[LibraryItem, Status]] = []
    shown: set[str] = set()

    def take(item: LibraryItem, status: Status) -> None:
        english = _text(item.payload.get("english"))
        if len(picked) < limit and english and _form(english) not in shown:
            shown.add(_form(english))
            picked.append((item, status))

    listed = await _listed(session, user_id, now, limit)
    # Due words first, then words of the level never met, and only then listed words that are not due yet:
    # practising those early changes nothing, so they must not crowd out new words («Practise more»).
    for item, status in listed:
        if status == "due":
            take(item, status)
    if len(picked) < limit:
        # Asked for with room to spare: some are dropped as a second form of a word already shown.
        for item in await _fresh(session, user_id, level, (limit - len(picked)) * 3):
            take(item, "new")
    for item, status in listed:
        if status == "seen":
            take(item, status)
    wanted = {normalise(word) for item, _ in picked for word in _candidates(item.payload)}
    english = [_text(item.payload.get("english")) for item, _ in picked]
    bank = await _known_words(session, wanted | {normalise(word) for word in english})
    cards = [
        _card(item, status, _distractors(item, bank, [w for w in english if _form(w) != _form(mine)]))
        for (item, status), mine in zip(picked, english, strict=True)
    ]
    return {"level": level, "words": cards, "counts": await counts(session, user_id, level, now)}


def _practise(word: LearnerWord, result: Result, now: datetime) -> None:
    """A due word moves like a warm-up review. One practised early keeps its date when it was right (cramming
    never makes a word «known») and comes back tomorrow when it was not. A known word stays known."""
    if word.known_at is not None:
        return
    if word.next_review_at <= now:
        apply_review(word, result, now)
    elif result == "again":
        word.step = 0
        word.next_review_at = now + AGAIN_WAIT


async def _addable(session: AsyncSession, word_ids: list[str]) -> set[str]:
    if not word_ids:
        return set()
    rows = await session.scalars(
        select(LibraryItem.id).where(
            _WORDS, LibraryItem.id.in_(word_ids), LibraryItem.retired_at.is_(None), _QUIZZABLE
        )
    )
    return set(rows.all())


async def post_results(
    session: AsyncSession, user_id: uuid.UUID, answers: list[VocabularyAnswer], now: datetime
) -> dict[str, Any]:
    """Applies each card's result once (a word sent twice counts the first time) and returns the words'
    new state. A word new to the learner joins their list, first review tomorrow; an id that is not a word
    of the bank is left out of the answer."""
    results = {a.id: a.result for a in reversed(answers)}
    ids = list(results)
    # Row locks: two posts at once must not both move a word.
    rows = await session.scalars(
        select(LearnerWord)
        .where(LearnerWord.user_id == user_id, LearnerWord.word_id.in_(ids))
        .with_for_update()
    )
    mine = {word.word_id: word for word in rows.all()}
    for word_id, word in mine.items():
        _practise(word, results[word_id], now)
    for word_id in await _addable(session, [i for i in ids if i not in mine]):
        await add_word(session, user_id, word_id, SOURCE, now, now + FIRST_WORD_REVIEW)
    await session.commit()
    rows = await session.scalars(
        select(LearnerWord).where(LearnerWord.user_id == user_id, LearnerWord.word_id.in_(ids))
    )
    state = {word.word_id: word for word in rows.all()}
    order = list(dict.fromkeys(a.id for a in answers))
    level = await learner_level(session, user_id)
    return {
        "items": [
            {
                "id": word_id,
                "step": state[word_id].step,
                "known": state[word_id].known_at is not None,
                "next_review_at": state[word_id].next_review_at.isoformat(),
            }
            for word_id in order
            if word_id in state
        ],
        "counts": await counts(session, user_id, level, now),
    }
