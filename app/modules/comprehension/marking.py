"""Marking a listening or reading answer on the server, like practice exercises are marked."""

from typing import Any

from app.modules.comprehension.views import question_mode
from app.modules.practice.exercises import normalise


def mark(question: dict[str, Any], answer: str) -> bool:
    given = normalise(answer)
    if not given:
        return False
    if question_mode(question) == "type":
        return any(normalise(a) == given for a in question.get("accepted") or [] if isinstance(a, str))
    return any(
        o.get("is_correct") is True and normalise(str(o.get("text") or "")) == given
        for o in question.get("options") or []
    )
