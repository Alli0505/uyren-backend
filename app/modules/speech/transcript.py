"""Turns Soniox-style tokens into text, the share of words in each language, and timed words."""

import re
from collections import Counter

from app.modules.speech.ports import Token, Transcript, Word

_MARKERS = {"<fin>", "<end>"}


def _words(tokens: list[Token]) -> list[tuple[str, str | None]]:
    words: list[tuple[str, str | None]] = []
    for token in tokens:
        if token.text in _MARKERS:
            continue
        starts_word = not words or token.text.startswith(" ")
        if starts_word:
            words.append((token.text.strip(), token.language))
        else:
            text, language = words[-1]
            words[-1] = (text + token.text, language)
    return words


_PUNCTUATION = re.compile(r"^[^\w]+$")


def timed_words(tokens: list[Token]) -> tuple[Word, ...]:
    """Pieces of words become words (a piece that starts with a space starts one; punctuation sticks to the
    word before). A word's confidence is its least sure piece. Empty when the tokens carry no timings."""
    words: list[Word] = []
    for token in tokens:
        core = token.text.strip()
        if not core or token.text in _MARKERS or token.start_ms is None:
            continue
        confidence = 1.0 if token.confidence is None else token.confidence
        end = token.end_ms if token.end_ms is not None else token.start_ms
        if words and not token.text.startswith(" "):
            last = words[-1]
            joined = Word(
                last.text + core,
                last.start_ms,
                max(last.end_ms, end),
                last.language,
                last.confidence if _PUNCTUATION.match(core) else min(last.confidence, confidence),
            )
            words[-1] = joined
            continue
        words.append(Word(core, token.start_ms, end, token.language or "en", confidence))
    return tuple(words)


def build_transcript(tokens: list[Token]) -> Transcript:
    text = "".join(t.text for t in tokens if t.text not in _MARKERS).strip()
    words = timed_words(tokens)
    counted = [lang for word, lang in _words(tokens) if lang and any(ch.isalnum() for ch in word)]
    if not counted:
        return Transcript(text=text, words=words)
    counts = Counter(counted)
    total = len(counted)
    languages = {lang: round(n / total, 2) for lang, n in counts.items()}
    return Transcript(text=text, languages=languages, words=words)
