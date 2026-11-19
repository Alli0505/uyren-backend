"""A mission script built from one tilmate speaking task: Dana's opening, one turn per point, the card."""

import re
import uuid
from dataclasses import dataclass
from typing import Any

from app.modules.speech.ports import Transcript

MIN_WORDS = {"A1": 3, "A2": 4, "B1": 5, "B2": 6, "C1": 7}
# The level-check call (docs/placement-v1.md): what the app sends in `start`, and what its runs record.
PLACEMENT_REF = "placement"
PLACEMENT_TASK_ID = "placement"
# tilmate's instruction says "one recording, nobody answers"; in a mission Dana answers, so we use our own.
DIALOGUE_INSTRUCTION_KK = "Дананың сұрақтарына карточкаға қарап, ағылшынша жауап беріңіз."
DIALOGUE_INSTRUCTION_RU = "Отвечайте Дане по-английски, глядя на карточку."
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


def _sentence(text: str) -> str:
    text = text.strip()
    return text[:1].upper() + text[1:]


def _ask(goal: str) -> str:
    goal = goal.strip()
    return _sentence(goal) if goal.endswith("?") else f"Please {goal.rstrip('.')}."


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
    )


def english_words(transcript: Transcript) -> int:
    return len(_WORD.findall(transcript.text)) if transcript.english_share >= 0.5 else 0


def covers(script: MissionScript, heard: Transcript) -> bool:
    """Until an LLM judges answers, a real English answer of the level's length covers the point asked."""
    return english_words(heard) >= script.min_words
