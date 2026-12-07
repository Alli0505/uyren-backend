"""A mission script built from one tilmate speaking task: Dana's opening, one turn per point, the card."""

import re
import uuid
from dataclasses import dataclass
from typing import Any

from app.modules.speech.ports import Transcript

MIN_WORDS = {"A1": 3, "A2": 4, "B1": 5, "B2": 6, "C1": 7}
# Fallbacks when a task has no timing of its own: tilmate's level ranges (speak min/max), 60 s to prepare.
LEVEL_SPEAK_S = {"A1": (30, 60), "A2": (45, 75), "B1": (60, 90), "B2": (75, 120), "C1": (100, 150)}
DEFAULT_PREP_S = 60
# The level-check call (docs/placement-v1.md): what the app sends in `start`, and what its runs record.
PLACEMENT_REF = "placement"
PLACEMENT_TASK_ID = "placement"
# tilmate's instruction says "one recording, nobody answers"; in a mission Dana answers, so we use our own.
DIALOGUE_INSTRUCTION_KK = "Дананың сұрақтарына карточкаға қарап, ағылшынша жауап беріңіз."
DIALOGUE_INSTRUCTION_RU = "Отвечайте Дане по-английски, глядя на карточку."
DIALOGUE_INSTRUCTION_EN = "Look at the card and answer Dana in English."
# A recorded answer uses the task's own tilmate instruction; these cover tasks without one.
ANSWER_INSTRUCTION_KK = "Карточкадағы сұрақтарға бір жазбада жауап беріңіз."
ANSWER_INSTRUCTION_RU = "Ответьте на вопросы карточки в одной записи."
ANSWER_INSTRUCTION_EN = "Answer the questions on the card in one recording."
_WORD = re.compile(r"[A-Za-z']+")


@dataclass(frozen=True)
class Point:
    id: str
    goal: str  # tilmate's own wording, e.g. "say hello"
    ask: str  # what Dana says to lead the learner to it


@dataclass(frozen=True)
class Card:
    title: str
    situation: str
    lines: tuple[str, ...]
    format: str


@dataclass(frozen=True)
class MissionScript:
    ref: str  # what the app sent in `start`: a curriculum mission id or a tilmate task id
    task_id: str
    curriculum_mission_id: uuid.UUID | None
    level: str
    title: str
    type_name_kk: str
    type_name_ru: str
    instruction_kk: str
    instruction_ru: str
    opening: str
    closing: str
    card: Card
    points: tuple[Point, ...]
    min_words: int
    # Placement: any answer moves on to the next point, whatever its length or language.
    answer_advances: bool = False
    # The task's own timing (tilmate `prep_s`, `speak_min_s`, `speak_max_s`), seconds.
    prep_s: int = DEFAULT_PREP_S
    speak_min_s: int = 30
    speak_max_s: int = 60
    # The instruction for one recorded answer (the dialogue one above is for the socket).
    answer_instruction_kk: str = ANSWER_INSTRUCTION_KK
    answer_instruction_ru: str = ANSWER_INSTRUCTION_RU
    # English interface (the app shows it when its language is `en`).
    type_name_en: str = ""
    instruction_en: str = DIALOGUE_INSTRUCTION_EN
    answer_instruction_en: str = ANSWER_INSTRUCTION_EN


def _sentence(text: str) -> str:
    text = text.strip()
    return text[:1].upper() + text[1:]


def _ask(goal: str) -> str:
    goal = goal.strip()
    return _sentence(goal) if goal.endswith("?") else f"Please {goal.rstrip('.')}."


def _seconds(payload: dict[str, Any], key: str, fallback: int) -> int:
    value = payload.get(key)
    return value if isinstance(value, int) and 0 < value <= 600 else fallback


def script_from_task(
    payload: dict[str, Any], ref: str | None = None, curriculum_mission_id: uuid.UUID | None = None
) -> MissionScript:
    points = tuple(
        Point(f"p{i}", goal.strip(), _ask(goal))
        for i, goal in enumerate(payload["points_en"], start=1)
        if goal.strip()
    )
    title = payload["title_en"].strip()
    situation = payload["situation_en"].strip()
    first_ask = points[0].ask if points else ""
    prep_s, speak_min_s, speak_max_s = _timing(payload)
    return MissionScript(
        ref=ref or payload["id"],
        task_id=payload["id"],
        curriculum_mission_id=curriculum_mission_id,
        level=payload["level"],
        title=title,
        type_name_kk=payload.get("type_name_kk") or "",
        type_name_ru=payload.get("type_name_ru") or "",
        instruction_kk=DIALOGUE_INSTRUCTION_KK,
        instruction_ru=DIALOGUE_INSTRUCTION_RU,
        opening=" ".join(part for part in (f"{title}.", situation, first_ask) if part),
        closing=f"Well done! You finished “{title}”.",
        card=Card(
            title, situation, tuple(payload.get("card_en") or ()), payload.get("card_format") or "none"
        ),
        points=points,
        min_words=MIN_WORDS.get(payload["level"], 3),
        answer_instruction_kk=(payload.get("instruction_kk") or "").strip() or ANSWER_INSTRUCTION_KK,
        answer_instruction_ru=(payload.get("instruction_ru") or "").strip() or ANSWER_INSTRUCTION_RU,
        type_name_en=payload.get("type_name_en") or "",
        answer_instruction_en=(payload.get("instruction_en") or "").strip() or ANSWER_INSTRUCTION_EN,
        prep_s=prep_s,
        speak_min_s=speak_min_s,
        speak_max_s=speak_max_s,
    )


def _timing(payload: dict[str, Any]) -> tuple[int, int, int]:
    """(prep_s, speak_min_s, speak_max_s): the task's own values, else tilmate's range for the level."""
    low, high = LEVEL_SPEAK_S.get(payload["level"], (30, 60))
    speak_min = _seconds(payload, "speak_min_s", low)
    speak_max = max(_seconds(payload, "speak_max_s", high), speak_min)
    return _seconds(payload, "prep_s", DEFAULT_PREP_S), speak_min, speak_max


def english_words(transcript: Transcript) -> int:
    return len(_WORD.findall(transcript.text)) if transcript.english_share >= 0.5 else 0


def covers(script: MissionScript, heard: Transcript) -> bool:
    """Until an LLM judges answers, a real English answer of the level's length covers the point asked."""
    return english_words(heard) >= script.min_words
