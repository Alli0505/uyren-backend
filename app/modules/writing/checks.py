"""Checks that need no AI, run on every text before it is counted (docs/writing-v1.md, tilmate guide §4.3).
A text stopped here is stored with its status but never takes the day's mission."""

import re

from app.modules.assessment.safety import contains_profanity
from app.modules.writing.models import COPIED, NOT_ENGLISH, TOO_SHORT, UNSAFE

# tilmate's word: letters/digits, joined by an apostrophe or hyphen (I'm, well-known).
WORD = re.compile(r"[A-Za-z0-9]+(['’-][A-Za-z0-9]+)*")
TOO_SHORT_SHARE = 0.30
NGRAM = 4
# Below this many words the language test is skipped (the length check speaks first anyway).
MIN_WORDS_FOR_LANGUAGE = 8
# An English text of a few sentences always has some of these; Kazakh or Russian in Latin letters has none.
MIN_COMMON_SHARE = 0.15
_COMMON_WORDS = """
a an the i you he she it we they me him her us them my your his its our their this that these
those is am are was were be been being have has had do does did will would can could shall
should may might must and or but so because if when then than as at by for from in into of on to
with about after before over not no yes very too also just there here what who where why how
which all some any much many more most go goes went come came get got like want need see say
said make made take took know think please sorry thank thanks hi hello dear best love wishes
regards
"""
COMMON = frozenset(_COMMON_WORDS.split())
_LETTER = re.compile(r"[^\W\d_]")
_LATIN = re.compile(r"[A-Za-z]")
_SENTENCE_END = re.compile(r"[.!?\n]")
_ELLIPSIS = re.compile(r"(…|\.\.\.)\s*$")


def word_count(text: str) -> int:
    return sum(1 for _ in WORD.finditer(text))


def _mostly_not_latin(text: str) -> bool:
    letters = _LETTER.findall(text)
    return bool(letters) and len(_LATIN.findall(text)) / len(letters) < 0.5


def _few_english_words(text: str) -> bool:
    words = [m.group(0).lower() for m in WORD.finditer(text)]
    if len(words) < MIN_WORDS_FOR_LANGUAGE:
        return False
    return sum(w in COMMON for w in words) / len(words) < MIN_COMMON_SHARE


def _tokens(text: str) -> list[str]:
    """Words lower-cased; numbers become `<n>` and capitalised words inside a sentence `<name>`, so changing
    names, places and numbers does not hide a copy."""
    tokens: list[str] = []
    sentence_start = True
    position = 0
    for match in WORD.finditer(text):
        if _SENTENCE_END.search(text[position : match.start()]):
            sentence_start = True
        word = match.group(0)
        if word.isdigit():
            tokens.append("<n>")
        elif word[0].isupper() and not sentence_start and word != "I":
            tokens.append("<name>")
        else:
            tokens.append(word.lower())
        sentence_start = False
        position = match.end()
    return tokens


def _segments(text: str, phrases: list[str]) -> list[list[str]]:
    """The text split where a task phrase was used: those may be copied, and no 4-gram spans the cut."""
    parts = [text]
    for phrase in phrases:
        cleaned = _ELLIPSIS.sub("", phrase).strip()
        if not cleaned:
            continue
        pattern = re.compile(re.escape(cleaned), re.IGNORECASE)
        parts = [piece for part in parts for piece in pattern.split(part)]
    return [_tokens(part) for part in parts]


def _ngrams(segments: list[list[str]]) -> list[tuple[str, ...]]:
    return [tuple(seg[i : i + NGRAM]) for seg in segments for i in range(len(seg) - NGRAM + 1)]


def copy_share(text: str, model_text: str, phrases: list[str]) -> float:
    """Share of the learner's 4-word runs that also appear in the model answer (0 when there are none)."""
    learner = _ngrams(_segments(text, phrases))
    if not learner:
        return 0.0
    model = set(_ngrams(_segments(model_text, phrases)))
    return sum(gram in model for gram in learner) / len(learner)


def precheck(text: str, task: dict, model_text: str | None, copy_threshold: float) -> str | None:
    """The status that stops this text before grading, or None when it goes to the grader."""
    # A text in Cyrillic has almost no "words" by the rule above: say "write in English", not "write more".
    if _mostly_not_latin(text):
        return NOT_ENGLISH
    if word_count(text) < TOO_SHORT_SHARE * int(task.get("words_min") or 0):
        return TOO_SHORT
    if contains_profanity(text):
        return UNSAFE
    if _few_english_words(text):
        return NOT_ENGLISH
    phrases = [str(p) for p in task.get("phrases") or []]
    if model_text and copy_share(text, model_text, phrases) >= copy_threshold:
        return COPIED
    return None
