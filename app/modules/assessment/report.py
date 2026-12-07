"""The report after a mission. Provisional scale: 4 areas × 1.5 = 6, like tilmate Writing."""

from pydantic import BaseModel, Field

AREA_MAX = 1.5
MAX_TOTAL = 6.0
BANDS = ((5.4, "above"), (4.5, "at"), (3.6, "almost"))


class Area(BaseModel):
    id: str
    score: float | None
    max: float = AREA_MAX
    note_kk: str = ""
    note_ru: str = ""
    note_en: str = ""  # "" in reports graded before English was added
    not_scored: bool = False


class Correction(BaseModel):
    turn: int
    original: str
    better: str
    why_kk: str = ""
    why_ru: str = ""
    why_en: str = ""
    # Where `original` is in that turn's text (UTF-16), as in tilmate's Writing report; None if not located.
    start: int | None = None
    end: int | None = None
    kind: str = "grammar"  # grammar | vocabulary | other
    topic_id: str | None = None  # a tilmate grammar topic to practise (GET /v1/grammar_items?topic_id=…)
    topic_name_ru: str = ""
    topic_name_kk: str = ""
    topic_name_en: str = ""


class Praise(BaseModel):
    turn: int
    start: int
    end: int
    original: str
    comment_kk: str = ""
    comment_ru: str = ""
    comment_en: str = ""


class Priority(BaseModel):
    text_kk: str
    text_ru: str
    text_en: str = ""
    topic_id: str | None = None
    topic_name_ru: str = ""
    topic_name_kk: str = ""
    topic_name_en: str = ""


class PointResult(BaseModel):
    id: str
    goal: str
    covered: bool


class TurnSummary(BaseModel):
    index: int
    point_id: str | None
    text: str
    rescue: bool


class Report(BaseModel):
    status: str  # done | partial | blocked
    grader: str
    provisional: bool = True
    level: str
    total: float | None = None
    max_total: float = MAX_TOTAL
    band: str | None = None
    areas: list[Area] = Field(default_factory=list)
    languages: dict[str, float] = Field(default_factory=dict)
    points: list[PointResult] = Field(default_factory=list)
    turns: list[TurnSummary] = Field(default_factory=list)
    corrections: list[Correction] = Field(default_factory=list)
    praise_kk: str = ""
    praise_ru: str = ""
    praise_en: str = ""
    practise_words: list[str] = Field(default_factory=list)
    # Words the pronunciation scorer flagged: {"word", "accuracy" (0–100), "error"}.
    pronunciation_words: list[dict] = Field(default_factory=list)
    praise: list[Praise] = Field(default_factory=list)  # phrases that went well, located like corrections
    priorities: list[Priority] = Field(default_factory=list)  # "next step": up to 3, with grammar topics
    word_count: int | None = None
    # Added when the report is read: totals of the learner's earlier graded answers to the same task.
    history: list[float] = Field(default_factory=list)


def total_for(areas: list[Area]) -> float | None:
    """Sum of scored areas, scaled to 6 when some are not scored (e.g. pronunciation); None if none are."""
    scored = [a.score for a in areas if a.score is not None and not a.not_scored]
    if not scored:
        return None
    return round(sum(scored) * MAX_TOTAL / (AREA_MAX * len(scored)), 1)


def band_for(total: float | None) -> str | None:
    if total is None:
        return None
    return next((name for threshold, name in BANDS if total >= threshold), "below")
