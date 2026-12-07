"""What grading a text needs: a grader (stub without a key, Claude with one) behind one port."""

from dataclasses import dataclass, field
from typing import Any, Protocol

from app.modules.library.repository import GrammarTopic
from app.modules.writing.scoring import GraderResult


class WritingGradingFailed(Exception):
    """The grader gave nothing usable this time; the job retries."""


@dataclass(frozen=True)
class WritingGradeInput:
    text: str
    task: dict[str, Any]  # the tilmate task row
    level: str
    rubric_d: list[dict[str, Any]]  # the D sub-criteria the grader scores
    topics: list[GrammarTopic] = field(default_factory=list)  # grammar topics a correction may point to
    lang: str = "en"  # the report language: en | kk | ru


class WritingGrader(Protocol):
    name: str

    async def grade(self, data: WritingGradeInput) -> GraderResult: ...
