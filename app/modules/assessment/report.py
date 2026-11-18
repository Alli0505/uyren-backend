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
    not_scored: bool = False


class Correction(BaseModel):
    turn: int
    original: str
    better: str
    why_kk: str = ""
    why_ru: str = ""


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
    practise_words: list[str] = Field(default_factory=list)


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
