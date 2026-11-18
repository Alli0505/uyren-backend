"""Stops grading when an answer contains swearing in English, Russian or Kazakh speech (tilmate rule)."""

import re

_PATTERNS = [
    # English
    r"\bfuck\w*",
    r"\bmotherfuck\w*",
    r"\bshit\w*",
    r"\bbitch\w*",
    r"\bcunts?\b",
    r"\basshole\w*",
    r"\bdickhead\w*",
    r"\bpussy\b",
    r"\bbastards?\b",
    r"\bwhores?\b",
    r"\bsluts?\b",
    # Russian (speech-to-text writes "е" for "ё"); prefixes are listed so words like "застрахуйте" stay clean
    r"\bбля\w*",
    r"\bсук(а|и|е|у|ой)\b",
    r"\b(на|по|ни|до|за|от|о)?ху[йяеёи]\w*",
    r"\bпизд\w*",
    r"\b(за|вы|на|по|у|от|до|раз|съ|из)?[её]б(а|у|ё|е|и|л|н)\w*",
    r"\bмуда(к|ч)\w*",
    r"\bшлюх\w*",
    r"\bжоп\w*",
    r"\bговн\w*",
    r"\bпид(о)?р\w*",
    r"\bзалуп\w*",
    r"\bг[ао]ндон\w*",
    # Kazakh
    r"\bсіг(ей|у|ейін|ем|ді)\w*",
    r"\bсіктір\w*",
    r"\bсік(ті|тім|ейін|кен)\b",
    r"\bқотақ\w*",
]

_PROFANITY = re.compile("|".join(_PATTERNS), re.IGNORECASE)


def contains_profanity(text: str) -> bool:
    return bool(_PROFANITY.search(text or ""))
