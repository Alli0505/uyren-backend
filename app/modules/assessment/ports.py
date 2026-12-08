"""What grading needs: a grader (stub now, Claude later) and an optional pronunciation scorer (Azure)."""

from dataclasses import dataclass, field
from typing import Protocol

from app.modules.assessment.report import Area, Correction, Praise, Priority
from app.modules.library.repository import GrammarTopic
from app.modules.mission.script import MissionScript


@dataclass(frozen=True)
class TurnInput:
    index: int
    point_id: str | None
    text: str
    languages: dict[str, float]
    rescue: bool
    covered: bool
    duration_ms: int

    @property
    def english(self) -> bool:
        return bool(self.text) and not self.rescue and self.languages.get("en", 0.0) >= 0.5


@dataclass(frozen=True)
class PronunciationResult:
    score: float  # 0..AREA_MAX (2.5)
    words: list[dict] = field(default_factory=list)


@dataclass(frozen=True)
class GradeInput:
    script: MissionScript
    turns: list[TurnInput]
    pronunciation: PronunciationResult | None
    # Grammar topics at or below the task's level that corrections may point to (from the library copy).
    grammar_topics: list[GrammarTopic] = field(default_factory=list)


@dataclass(frozen=True)
class GradeOutput:
    grader: str
    areas: list[Area]
    corrections: list[Correction]
    praise_kk: str
    praise_ru: str
    practise_words: list[str]
    provisional: bool = True
    # Point ids the answer covered, when the grader judges it (one recorded answer); None = from the turns.
    points_covered: tuple[str, ...] | None = None
    praise: list[Praise] = field(default_factory=list)
    praise_en: str = ""
    priorities: list[Priority] = field(default_factory=list)


class Grader(Protocol):
    async def grade(self, data: GradeInput) -> GradeOutput: ...


class PronunciationScorer(Protocol):
    async def score(self, english_turn_audio: list[bytes], level: str) -> PronunciationResult | None: ...
