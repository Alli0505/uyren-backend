"""Scores a text the way tilmate's rubric says (guide §4.3): the model judges the D sub-criteria and each body
sentence; the M sub-criteria are counted here, never by the model."""

import math
from collections import Counter
from dataclasses import dataclass, field

SUB_MAX = 0.3
# How much a sentence counts towards accuracy, by the worst error of that kind in it.
SEVERITY_WEIGHT = {"none": 1.0, "minor": 0.5, "serious": 0.2, "lost": 0.0}
ACCURACY_CODES = ("O5", "V2", "V3", "G2", "G3")
ACCURACY_FLOOR, ACCURACY_TOP = 0.50, 0.95
OVER_MAX_SHARE = 1.3
BANDS = (("above", 5.4), ("at", 4.5), ("almost", 3.6))


@dataclass(frozen=True)
class GraderResult:
    """What a grader returns: judgements only, no totals (code adds those)."""

    off_topic: bool
    unsafe: bool
    points_covered: list[bool]
    d_scores: dict[str, tuple[float, str]]  # code → (score, why)
    sentences: list[dict[str, str]]  # per body sentence: code → none | minor | serious | lost
    corrections: list[dict] = field(default_factory=list)
    praise: list[dict] = field(default_factory=list)
    summary: str = ""
    strengths: list[str] = field(default_factory=list)
    priorities: list[dict] = field(default_factory=list)
    improved_text: str = ""


def _clamp(value: float) -> float:
    return round(min(max(value, 0.0), SUB_MAX), 2)


def c1(covered: list[bool]) -> float:
    return _clamp(SUB_MAX * sum(covered) / len(covered)) if covered else 0.0


def c5(words: int, lo: int, hi: int) -> float:
    if lo <= words <= hi * OVER_MAX_SHARE:
        return SUB_MAX
    if words > hi * OVER_MAX_SHARE:
        return 0.2
    half = lo / 2
    return _clamp(SUB_MAX * (words - half) / half) if half else 0.0


def accuracy(sentences: list[dict[str, str]], code: str) -> float:
    if not sentences:
        return SUB_MAX
    ratio = sum(SEVERITY_WEIGHT.get(s.get(code, "none"), 1.0) for s in sentences) / len(sentences)
    return _clamp(SUB_MAX * (ratio - ACCURACY_FLOOR) / (ACCURACY_TOP - ACCURACY_FLOOR))


def g4(corrections: list[dict]) -> float:
    topics = Counter(c.get("topic_id") for c in corrections if c.get("topic_id"))
    repeated = sum(1 for n in topics.values() if n >= 2)
    return (0.3, 0.2, 0.1)[repeated] if repeated < 3 else 0.0


def snap_d(score: float) -> float:
    """The nearest of 0 / 0.1 / 0.2 / 0.3; a tie goes up (in the learner's favour)."""
    return min(max(math.floor(score * 10 + 0.5 + 1e-9) / 10, 0.0), SUB_MAX)


def band_for(total: float) -> str:
    return next((band for band, floor in BANDS if total >= floor - 1e-9), "below")
