"""What grading needs: a grader (Claude, or the stub without a key) and an optional speech scorer (Azure)."""

from dataclasses import dataclass, field
from typing import Protocol

from app.modules.assessment.report import Area, Correction, Facts, Praise, Priority, SkillText
from app.modules.assessment.six_skills import Candidate, Heard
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
class Clip:
    """One English recording to score, with the stretches (ms) heard as Kazakh or Russian to leave out."""

    audio: bytes
    skip: tuple[tuple[int, int], ...] = ()


@dataclass(frozen=True)
class PronunciationResult:
    """The three measured skills, each 0–100 (None = not measured), and the words worth practising."""

    accuracy: int | None
    fluency: int | None
    prosody: int | None
    words: list[dict] = field(default_factory=list)  # {"word", "accuracy" (0–100), "error"}
    mispronounced: list[str] = field(default_factory=list)  # hard to understand (< 60), fillers left out


@dataclass(frozen=True)
class GradeInput:
    script: MissionScript
    turns: list[TurnInput]
    pronunciation: PronunciationResult | None
    # Grammar topics at or below the task's level that corrections may point to (from the library copy).
    grammar_topics: list[GrammarTopic] = field(default_factory=list)
    words: list[Heard] = field(default_factory=list)  # every heard word, in order; the grader cites indexes
    facts: Facts | None = None
    swear_candidates: list[Candidate] = field(default_factory=list)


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
    # The report's texts for all six skills: skill id → language (kk, ru, en) → texts.
    texts: dict[str, dict[str, SkillText]] = field(default_factory=dict)
    # Word index → {"is_swear", "severity"}: the grader's verdict on list finds, and words it found itself.
    swear_verdicts: dict[int, dict] = field(default_factory=dict)
    # Word index → "ru" | "kk" | "en": the grader's language for each word the service heard as not English.
    language_labels: dict[int, str] = field(default_factory=dict)


class Grader(Protocol):
    async def grade(self, data: GradeInput) -> GradeOutput: ...


class PronunciationScorer(Protocol):
    async def score(self, clips: list[Clip], level: str) -> PronunciationResult | None: ...
