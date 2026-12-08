"""The learner's word list (docs/practice-v1.md): words a report pointed at, whether they were used in speech,
and a spaced recall review in the warm-up."""

import random
import re
import uuid
from datetime import datetime, timedelta
from typing import Any, cast

from sqlalchemy import CursorResult, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.modules.assessment.report import Report
from app.modules.content.models import TilmateTask
from app.modules.library.models import LibraryItem
from app.modules.mission.runs import MissionRun
from app.modules.practice.exercises import normalise
from app.modules.practice.models import LearnerWord
from app.modules.practice.sets import learner_level
from app.modules.review.spacing import AGAIN_WAIT, LAST_STEP, RIGHT_WAITS, Result

FIRST_WORD_REVIEW = timedelta(days=1)
WARMUP_WORDS = 5
CHOICES = 4
_TOKEN = re.compile(r"[a-z']+")
_SIBILANT_ES = ("ses", "xes", "zes", "ches", "shes")  # boxes, dishes: -es; places, plates: only -s
MIN_STEM = 3


def _strip_suffix(token: str) -> str:
    for suffix in ("ing", "ed"):
        if token.endswith(suffix) and len(token) - len(suffix) >= MIN_STEM:
            return token[: -len(suffix)]
    if token.endswith(_SIBILANT_ES) and len(token) - 2 >= MIN_STEM:
        return token[:-2]
    if token.endswith("s") and not token.endswith("ss") and len(token) - 1 >= MIN_STEM:
        return token[:-1]
    return token


def _stem(token: str) -> str:
    """A word and its -s/-es/-ed/-ing forms share one stem: places, placing → plac; glasses → glass."""
    stem = _strip_suffix(token)
    return stem[:-1] if stem.endswith("e") and len(stem) - 1 >= MIN_STEM else stem


def stems(text: str) -> list[str]:
    return [_stem(t) for t in _TOKEN.findall(normalise(text).replace("-", " "))]


def _report_words(report: Report) -> list[str]:
    words = [*report.practise_words, *(str(w.get("word") or "") for w in report.pronunciation_words)]
    return list(dict.fromkeys(normalise(w) for w in words if w.strip()))


def _rank(item: LibraryItem, theme: str, level: str) -> tuple[int, int]:
    return (item.payload.get("topic_name") != theme, item.level != level)


async def _matches(session: AsyncSession, words: list[str]) -> dict[str, list[LibraryItem]]:
    rows = await session.scalars(
        select(LibraryItem).where(
            LibraryItem.source == "vocab_words",
            LibraryItem.retired_at.is_(None),
            func.lower(LibraryItem.payload["english"].astext).in_(words),
        )
    )
    found: dict[str, list[LibraryItem]] = {}
    for item in rows.all():
        if item.payload.get("quizzable") is False:
            continue
        found.setdefault(normalise(str(item.payload.get("english") or "")), []).append(item)
    return found


async def collect_from_report(
    session: AsyncSession,
    run: MissionRun,
    report: Report,
    now: datetime,
    first_review: datetime | None = None,
) -> None:
    """Words to practise and words Azure flagged join the list; one tilmate word each, never twice."""
    words = _report_words(report)
    if not words:
        return
    task = await session.get(TilmateTask, run.tilmate_task_id)
    theme = task.theme if task else ""
    level = await learner_level(session, run.user_id)
    matches = await _matches(session, words)
    for word in words:
        candidates = matches.get(word)
        if not candidates:
            continue  # not in tilmate's word list: skipped in v1
        best = min(candidates, key=lambda i: _rank(i, theme, level))
        await add_word(session, run.user_id, best.id, "report", now, first_review or now + FIRST_WORD_REVIEW)


async def add_word(
    session: AsyncSession,
    user_id: uuid.UUID,
    word_id: str,
    source: str,
    now: datetime,
    first_review: datetime,
) -> bool:
    """Adds the word to the learner's list; False when it was already there (the row is left as it is)."""
    result = await session.execute(
        insert(LearnerWord)
        .values(
            id=uuid.uuid4(),
            user_id=user_id,
            word_id=word_id,
            source=source,
            seen_at=now,
            step=0,
            next_review_at=first_review,
        )
        .on_conflict_do_nothing(index_elements=["user_id", "word_id"])
    )
    return cast(CursorResult[Any], result).rowcount == 1


async def _with_payloads(
    session: AsyncSession, words: list[LearnerWord]
) -> list[tuple[LearnerWord, dict[str, Any]]]:
    if not words:
        return []
    rows = await session.scalars(
        select(LibraryItem).where(
            LibraryItem.source == "vocab_words", LibraryItem.id.in_([w.word_id for w in words])
        )
    )
    payloads = {item.id: item.payload for item in rows.all()}
    return [(w, payloads[w.word_id]) for w in words if w.word_id in payloads]


async def mark_used(session: AsyncSession, user_id: uuid.UUID, transcript: str, now: datetime) -> None:
    """Words of the list heard in an answer are «used» (once). Simple forms count: -s, -es, -ed, -ing."""
    heard = stems(transcript)
    if not heard:
        return
    spoken = " " + " ".join(heard) + " "
    unused = (
        await session.scalars(
            select(LearnerWord).where(LearnerWord.user_id == user_id, LearnerWord.used_at.is_(None))
        )
    ).all()
    for word, payload in await _with_payloads(session, list(unused)):
        phrase = " ".join(stems(str(payload.get("english") or "")))
        if phrase and f" {phrase} " in spoken:
            word.used_at = now


def word_card(word: LearnerWord, payload: dict[str, Any]) -> dict[str, Any]:
    english = str(payload.get("english") or "")
    wrong = payload.get("kk_to_en_wrong") or payload.get("ru_to_en_wrong") or []
    choices = [english, *[w for w in wrong if w != english][: CHOICES - 1]]
    random.shuffle(choices)  # noqa: S311  (order only)
    return {
        "id": str(word.id),
        "english": english,
        "meaning_kk": str(payload.get("kazakh") or ""),
        "meaning_ru": str(payload.get("russian_plain") or payload.get("russian") or ""),
        "choices": choices,
    }


async def due_words(
    session: AsyncSession, user_id: uuid.UUID, now: datetime, limit: int = WARMUP_WORDS
) -> list[dict[str, Any]]:
    words = (
        await session.scalars(
            select(LearnerWord)
            .where(
                LearnerWord.user_id == user_id,
                LearnerWord.known_at.is_(None),
                LearnerWord.next_review_at <= now,
            )
            .order_by(LearnerWord.next_review_at, LearnerWord.id)
            .limit(limit)
        )
    ).all()
    return [word_card(w, p) for w, p in await _with_payloads(session, list(words))]


async def due_word_count(session: AsyncSession, user_id: uuid.UUID, now: datetime) -> int:
    count = await session.scalar(
        select(func.count())
        .select_from(LearnerWord)
        .where(
            LearnerWord.user_id == user_id, LearnerWord.known_at.is_(None), LearnerWord.next_review_at <= now
        )
    )
    return count or 0


def apply_review(word: LearnerWord, result: Result, now: datetime) -> None:
    """One spaced-review step for a due word: «again» starts over tomorrow, «right» waits longer each time
    and, at the last step, makes the word known."""
    if result == "again":
        word.step = 0
        word.next_review_at = now + AGAIN_WAIT
    elif word.step >= LAST_STEP:
        word.known_at = now
    else:
        word.next_review_at = now + RIGHT_WAITS[word.step]
        word.step += 1


async def review_word(
    session: AsyncSession, user_id: uuid.UUID, word_id: uuid.UUID, result: Result, now: datetime
) -> dict[str, Any]:
    # Row lock: two taps at once must not both move the word.
    word = await session.scalar(
        select(LearnerWord).where(LearnerWord.id == word_id, LearnerWord.user_id == user_id).with_for_update()
    )
    if word is None:
        raise AppError("not_found", "No such word", 404)
    if word.known_at is not None or word.next_review_at > now:
        raise AppError("not_due", "This word is not due for review", 409)
    apply_review(word, result, now)
    await session.commit()
    return {"id": str(word.id), "step": word.step, "known": word.known_at is not None}
