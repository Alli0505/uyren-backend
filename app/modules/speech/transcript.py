"""Turns Soniox-style tokens into text plus the share of words in each language."""

from collections import Counter

from app.modules.speech.ports import Token, Transcript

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


def build_transcript(tokens: list[Token]) -> Transcript:
    text = "".join(t.text for t in tokens if t.text not in _MARKERS).strip()
    counted = [lang for word, lang in _words(tokens) if lang and any(ch.isalnum() for ch in word)]
    if not counted:
        return Transcript(text=text)
    counts = Counter(counted)
    total = len(counted)
    return Transcript(text=text, languages={lang: round(n / total, 2) for lang, n in counts.items()})
