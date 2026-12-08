"""The report after a speaking mission. Provisional scale: 4 areas × 2.5 = 10 (owner, 8 Dec 2026).

Reports graded before that are out of 6 (4 areas × 1.5) and are never rewritten: every report carries its own
`max_total` and each area its own `max`. Whatever compares or mixes reports first brings them to the current
scale with the helpers below (docs/assessment-v1.md, "The scale").
"""

from typing import Any

from pydantic import BaseModel, Field

AREA_MAX = 2.5
MAX_TOTAL = 10.0
# Reports stored before 8 Dec 2026; also what a stored report without `max` / `max_total` is taken to be.
LEGACY_AREA_MAX = 1.5
LEGACY_MAX_TOTAL = 6.0
# The old thresholds (5.4, 4.5, 3.6 of 6) × 10/6.
BANDS = ((9.0, "above"), (7.5, "at"), (6.0, "almost"))
# Area tiers as shares of the area's maximum, so one rule reads both scales: "good" was 1.2 of 1.5 (now 2.0 of
# 2.5), "weak" is below 0.7 of 1.5 (now below 1.17 of 2.5: a score of 1.1 or less).
GOOD_SHARE = 1.2 / LEGACY_AREA_MAX
WEAK_SHARE = 0.7 / LEGACY_AREA_MAX
_ROUNDING = 1e-9  # a score exactly on a threshold reaches it, whatever the division does to the last bit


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
    """Sum of scored areas, scaled to 10 when some are not scored (e.g. pronunciation); None if none are."""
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
