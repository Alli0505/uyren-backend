"""The report after a speaking mission: six skills, each out of 10, total out of 10 (owner's speaking tool,
11 Dec 2026; docs/assessment-v1.md, "Six skills").

Pronunciation, intonation and fluency are measured by the speech scorer (Azure); cover, grammar and vocabulary
are judged by the grader against the task's level. The total is the average of the scored skills minus points
for swear words, never below 0.

Reports graded before are never rewritten: 4 areas × 2.5 = 10 (8–11 Dec 2026) and 4 areas × 1.5 = 6 (before
8 Dec). Every report carries its own `max_total` and each area its own `max`; whatever compares or mixes
reports
first brings them to the current scale with the helpers below.
"""

from typing import Any

from pydantic import BaseModel, Field

AREA_MAX = 10.0  # a skill's 0–100 from the scorer or the grader, divided by 10
MAX_TOTAL = 10.0
SIX_SKILLS = "six-skills-v1"  # `Report.version` of reports graded on the six skills
# Reports stored before 8 Dec 2026; also what a stored report without `max` / `max_total` is taken to be.
LEGACY_AREA_MAX = 1.5
LEGACY_MAX_TOTAL = 6.0
# The old thresholds (5.4, 4.5, 3.6 of 6) × 10/6.
BANDS = ((9.0, "above"), (7.5, "at"), (6.0, "almost"))
# Skill tiers as shares of the skill's maximum, so one rule reads every scale (the tool's words): 90+
# Excellent,
# 75+ Strong, 60+ Good, below 60 Keep going. A skill below 60 % is weak (detours, "Things to improve").
EXCELLENT_SHARE = 0.9
GOOD_SHARE = 0.75
WEAK_SHARE = 0.6
_ROUNDING = 1e-9  # a score exactly on a threshold reaches it, whatever the division does to the last bit


class SkillText(BaseModel):
    """What the report says about one skill in one language: the «Nicely done» and the «improve» box."""

    praise_title: str = ""
    praise: str = ""
    improve_title: str = ""
    improve: str = ""


class Area(BaseModel):
    """One skill (six-skill reports) or one area (older reports)."""

    id: str
    score: float | None
    max: float = AREA_MAX
    # The box this skill sits in, in short (six-skill reports: the praise or the improve text).
    note_kk: str = ""
    note_ru: str = ""
    note_en: str = ""  # "" in reports graded before English was added
    not_scored: bool = False
    texts: dict[str, SkillText] = Field(default_factory=dict)  # by language: kk, ru, en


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


class HeardWord(BaseModel):
    """One word of the transcript as the report shows it: swear words masked, language as finally judged."""

    text: str
    lang: str
    start: int | None = None  # ms into the turn's recording; None for live turns
    end: int | None = None
    swear: bool = False


class TurnSummary(BaseModel):
    index: int
    point_id: str | None
    text: str  # swear words masked, same length (positions of corrections still hold)
    rescue: bool
    words: list[HeardWord] = Field(default_factory=list)


class Swear(BaseModel):
    """A counted swear word: where it is (UTF-16, like corrections), how bad, and what it cost."""

    turn: int
    start: int
    end: int
    severity: str  # mild | obscene | abuse
    points: float


class Pause(BaseModel):
    turn: int
    after_word: int  # index into that turn's `words`
    seconds: float


class Facts(BaseModel):
    """Measured from the transcript; English words a minute count English speaking time only."""

    seconds: float = 0.0
    words: int = 0
    english_words: int = 0
    wpm: int = 0
    english_share: int = 0  # percent of words
    long_pauses: list[Pause] = Field(default_factory=list)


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
    # Six-skill reports (version SIX_SKILLS); older reports keep the defaults.
    version: str = "areas-v1"
    average: float | None = None  # mean of the scored skills, before swear words
    deduction: float = 0.0
    swears: list[Swear] = Field(default_factory=list)
    nicely_done: list[str] = Field(default_factory=list)  # skill ids, best first
    to_improve: list[str] = Field(default_factory=list)  # skill ids, weakest first
    facts: Facts | None = None
    hard_words: list[str] = Field(default_factory=list)  # hard to understand (pronunciation below 60)


def total_for(areas: list[Area]) -> float | None:
    """Mean of the scored skills on the 10 scale (a skill not measured is left out); None if none are."""
    scored = [a.score for a in areas if a.score is not None and not a.not_scored]
    if not scored:
        return None
    return round(sum(scored) * MAX_TOTAL / (AREA_MAX * len(scored)), 1)


def band_for(total: float | None) -> str | None:
    if total is None:
        return None
    return next((name for threshold, name in BANDS if total >= threshold), "below")


def _number(value: Any) -> float | None:
    return float(value) if isinstance(value, int | float) and not isinstance(value, bool) else None


def normalised_total(report: dict[str, Any] | None) -> float | None:
    """A stored report's total on the current scale (out of `MAX_TOTAL`), by its own `max_total`; None when
    it has no number for one."""
    total = _number((report or {}).get("total"))
    if total is None:
        return None
    own_max = _number((report or {}).get("max_total")) or LEGACY_MAX_TOTAL
    return round(total * MAX_TOTAL / own_max, 1)


def normalised_area_score(area: dict[str, Any]) -> float | None:
    """A stored area's score on the current scale (out of `AREA_MAX`), by its own `max`."""
    score = _number(area.get("score"))
    if score is None:
        return None
    own_max = _number(area.get("max")) or LEGACY_AREA_MAX
    return round(score * AREA_MAX / own_max, 2)


def tier_share(score: float, own_max: float = AREA_MAX) -> float:
    """`score / own_max`, to compare with `GOOD_SHARE` / `WEAK_SHARE` using `>=`."""
    return score / own_max + _ROUNDING


def is_weak(area: Area) -> bool:
    share = area_share(area)
    return share is not None and tier_share(area.score or 0.0, area.max) < WEAK_SHARE


def area_share(area: Area) -> float | None:
    """The area's score as a share of its own maximum (0..1): how reports on different scales compare."""
    if area.score is None or area.not_scored or area.max <= 0:
        return None
    return area.score / area.max


def stored_report(raw: dict[str, Any]) -> Report:
    """A report read back from the database. One without `max_total` or an area `max` is an old one."""
    areas = [{"max": LEGACY_AREA_MAX, **a} for a in raw.get("areas") or [] if isinstance(a, dict)]
    return Report.model_validate({"max_total": LEGACY_MAX_TOTAL, **raw, "areas": areas})
