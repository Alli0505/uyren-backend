"""What a learner may put in their profile. Everything is checked here, at the boundary."""

import unicodedata
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

from app.modules.profile.models import AVATAR_MAX, BIO_MAX, NAME_MAX

# The app owns the pictures and their ids (it started with a1 … a8); the server only keeps the id.
AVATAR_PATTERN = rf"^[a-z0-9_-]{{1,{AVATAR_MAX}}}$"
Goal = Literal["work", "study", "travel", "exam", "move", "people", "culture", "self"]
MAX_GOALS = 3
MAX_MARKS_IN_A_ROW = 2
# Control characters (NUL, tab, newline, …), line and paragraph separators, lone surrogates, and format
# characters: bidi overrides and isolates, zero-width spaces and marks, the soft hyphen, the BOM.
_FORBIDDEN_CATEGORIES = frozenset({"Cc", "Zl", "Zp", "Cs", "Cf"})
_ZWJ = "\u200d"  # the one format character kept: it joins emoji (family, profession, flag sequences)
_COMBINING_MARKS = frozenset({"Mn", "Me"})
# Letters by category that draw nothing (Hangul fillers): they do not make a name visible.
_INVISIBLE_LETTERS = frozenset("\u3164\u115f\u1160\uffa0")


def _allowed(char: str) -> bool:
    return char == _ZWJ or unicodedata.category(char) not in _FORBIDDEN_CATEGORIES


def _stacks_marks(value: str) -> bool:
    run = 0
    for char in value:
        run = run + 1 if unicodedata.category(char) in _COMBINING_MARKS else 0
        if run > MAX_MARKS_IN_A_ROW:
            return True
    return False


def _one_line(raw: str) -> str:
    """NFC text on one line: trimmed, every run of whitespace a single space, nothing invisible that could
    reorder or hide text, no piles of combining marks."""
    value = unicodedata.normalize("NFC", raw.strip())
    if not all(_allowed(char) for char in value):
        raise ValueError("must be a single line without control or invisible formatting characters")
    if _stacks_marks(value):
        raise ValueError(f"must not stack more than {MAX_MARKS_IN_A_ROW} combining marks")
    return " ".join(value.split())


def _clean_name(raw: str) -> str:
    name = _one_line(raw)
    if not 1 <= len(name) <= NAME_MAX:
        raise ValueError(f"must be 1 to {NAME_MAX} characters")
    if not any(char.isalnum() and char not in _INVISIBLE_LETTERS for char in name):
        raise ValueError("must contain a letter or a digit")
    return name


def _clean_bio(raw: str) -> str:
    bio = _one_line(raw)
    if len(bio) > BIO_MAX:
        raise ValueError(f"must be at most {BIO_MAX} characters")
    return bio


def _distinct(goals: tuple[Goal, ...]) -> tuple[Goal, ...]:
    if len(set(goals)) != len(goals):
        raise ValueError("must not repeat a goal")
    return goals


class ProfileBody(BaseModel):
    model_config = ConfigDict(frozen=True)

    display_name: Annotated[str, AfterValidator(_clean_name)]
    avatar: Annotated[str, Field(pattern=AVATAR_PATTERN)] | None = None
    bio: Annotated[str, AfterValidator(_clean_bio)] = ""
    goals: Annotated[tuple[Goal, ...], Field(min_length=1, max_length=MAX_GOALS), AfterValidator(_distinct)]
