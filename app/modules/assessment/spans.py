"""Finds a quoted phrase in the learner's transcript, for corrections and praise (tilmate report format).

Positions are UTF-16 code units, as in tilmate's Writing report (`text.slice(start, end)` in JS, `NSString`
in Swift, `String` in Kotlin), into the turn's text exactly as stored. The quote is matched word by word,
ignoring case, punctuation and spacing between words (speech-to-text punctuation is noise); the stored
`original` then becomes the exact slice, so the app's own check `text.slice(start, end) == original` holds.
"""

import re
from dataclasses import dataclass

_WORDS = re.compile(r"\w+(?:['’]\w+)*")


@dataclass(frozen=True)
class Span:
    turn: int
    start: int  # UTF-16
    end: int  # UTF-16
    original: str


def utf16_index(text: str, index: int) -> int:
    return len(text[:index].encode("utf-16-le")) // 2


def _pattern(quote: str) -> re.Pattern[str] | None:
    words = _WORDS.findall(quote)
    if not words:
        return None
    # A straight and a curly apostrophe count as the same ("don't" = "don’t").
    escaped = (re.sub(r"['’]", "['’]", re.escape(w)) for w in words)
    return re.compile(r"(?<!\w)" + r"\W+".join(escaped) + r"(?!\w)", re.IGNORECASE)


class SpanFinder:
    """Finds non-overlapping spans: a phrase already used by an earlier correction or praise is skipped."""

    def __init__(self, turns: list[tuple[int, str]]) -> None:
        self._turns = turns
        self._taken: list[tuple[int, int, int]] = []  # (turn, start, end) in code points

    def _free(self, turn: int, start: int, end: int) -> bool:
        return all(t != turn or end <= s or start >= e for t, s, e in self._taken)

    def find(self, quote: str) -> Span | None:
        pattern = _pattern(quote)
        if pattern is None:
            return None
        for turn, text in self._turns:
            for match in pattern.finditer(text):
                if self._free(turn, match.start(), match.end()):
                    self._taken.append((turn, match.start(), match.end()))
                    return Span(
                        turn, utf16_index(text, match.start()), utf16_index(text, match.end()), match.group()
                    )
        return None
