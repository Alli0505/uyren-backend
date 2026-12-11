"""The six-skill rules of the owner's speaking tool (11 Dec 2026), as pure functions.

Heard words: the transcriber's timed words of each turn (or the turn's text split into words, for live turns),
each placed in the turn's text so swear words can be masked and located. Swear words: the owner's list finds
them; the grader confirms every `context` one; a word the speech service only *heard* counts when the service
was sure of it (`SWEAR_CONFIDENCE`). Boxes: the three weakest skills go to «Things to improve», the rest to
«Nicely done»; a skill at 90 % or more is always nicely done and one below 60 % always to improve.
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass, replace

from app.modules.assessment.profanity import check, mask
from app.modules.assessment.report import (
    EXCELLENT_SHARE,
    WEAK_SHARE,
    Area,
    Facts,
    HeardWord,
    Pause,
    Swear,
    area_share,
)
from app.modules.assessment.spans import utf16_index

# Fixed chart order, clockwise from the top (the tool's radar chart).
SKILLS = ("pronunciation", "intonation", "cover", "fluency", "grammar", "vocabulary")
MEASURED = (
    "pronunciation",
    "intonation",
    "fluency",
)  # the speech scorer's; the grader writes their texts only
JUDGED = ("cover", "grammar", "vocabulary")  # the grader's, against the task's level
TIE_PRIORITY = (
    "grammar",
    "vocabulary",
    "fluency",
    "pronunciation",
    "intonation",
    "cover",
)  # to "improve" first
IMPROVE_AT_MOST = 3
# Points off the total (out of 10) for each use; the tool takes 2 / 5 / 8 off 100.
DEDUCT = {"mild": 0.2, "obscene": 0.5, "abuse": 0.8}
# The tool counted a heard swear word at 0.50; the owner's rule is "only when the service's confidence
# for that
# word is high", so a mishearing never costs points.
SWEAR_CONFIDENCE = 0.8
LONG_PAUSE_MS = 2000
SPAN_JOIN_MS = 1500  # non-English words this close together are one stretch
_WORD = re.compile(r"\S+")  # as the speech service gives words: punctuation stays on the word
_LATIN_ONLY = re.compile(r"[A-Za-z'’\-.,!?:;]+")


@dataclass(frozen=True)
class Heard:
    """One heard word of one turn, placed in that turn's text (code points)."""

    turn: int
    text: str
    lang: str
    confidence: float
    char_start: int
    char_end: int
    start_ms: int | None = None
    end_ms: int | None = None


def heard_words(turn: int, text: str, timed: list[dict] | None, fallback_lang: str) -> list[Heard]:
    """The turn's words in order. Timed words are found in the text one after another; a word that cannot be
    found (the service joined pieces differently) keeps the place after the previous one."""
    if not timed:
        return [
            Heard(turn, m.group(), fallback_lang, 1.0, m.start(), m.end()) for m in _WORD.finditer(text or "")
        ]
    words: list[Heard] = []
    cursor = 0
    for w in timed:
        word = str(w.get("text", ""))
        at = (text or "").find(word, cursor) if word else -1
        start, end = (at, at + len(word)) if at >= 0 else (cursor, cursor)
        cursor = max(cursor, end)
        words.append(
            Heard(
                turn=turn,
                text=word,
                lang=str(w.get("lang") or fallback_lang),
                confidence=float(w.get("conf", 1.0)),
                char_start=start,
                char_end=end,
                start_ms=w.get("start"),
                end_ms=w.get("end"),
            )
        )
    return words


@dataclass(frozen=True)
class Candidate:
    """A word (or phrase) the list found: `index` is its first word; `last` its last (same for one word)."""

    index: int
    severity: str
    decide: str  # auto | model
    row: str
    last: int = -1

    @property
    def indexes(self) -> range:
        return range(self.index, max(self.last, self.index) + 1)


def swear_candidates(words: list[Heard], texts: dict[int, str]) -> list[Candidate]:
    """Runs the list over each turn's whole text (so phrases are found too) and maps every find to the first
    word it touches."""
    found: list[Candidate] = []
    for turn, text in texts.items():
        mine = [(i, w) for i, w in enumerate(words) if w.turn == turn]
        for hit in check(text):
            touched = [i for i, w in mine if w.char_start < hit.end and hit.start < w.char_end]
            if touched and all(c.index != touched[0] for c in found):
                found.append(Candidate(touched[0], hit.severity, hit.decide, hit.id, touched[-1]))
    return found


def fix_labels(
    words: list[Heard], candidates: Iterable[Candidate], grader_labels: dict[int, str]
) -> list[Heard]:
    """Labels the speech service gets wrong in a predictable way, then the grader's own labels: a word in
    Latin
    letters inside a Kazakh / Russian sentence is English; a word found by a Russian row of the list is
    Russian; the grader tells Kazakh from Russian (the service often mixes them up)."""
    russian = {c.index for c in candidates if c.row.startswith("RU-")}
    fixed = []
    for i, w in enumerate(words):
        lang = w.lang
        if lang != "en" and _LATIN_ONLY.fullmatch(w.text):
            lang = "en"
        if i in russian and lang != "en":
            lang = "ru"
        if lang != "en" and grader_labels.get(i) in ("ru", "kk", "en"):
            lang = grader_labels[i]
        fixed.append(replace(w, lang=lang))
    return fixed


def counted_swears(
    words: list[Heard], candidates: list[Candidate], verdicts: dict[int, dict]
) -> list[tuple[int, str]]:
    """(word index, severity) of every swear word that costs points. A list find counts when the list is sure
    or the grader says so; the grader may add words no list knows (insults made of ordinary words). Either way
    the speech service must have been sure it heard the word."""
    counted: list[tuple[int, str]] = []
    for c in candidates:
        verdict = verdicts.get(c.index)
        is_swear = bool(verdict["is_swear"]) if verdict else c.decide == "auto"
        if is_swear and words[c.index].confidence >= SWEAR_CONFIDENCE:
            counted.append((c.index, (verdict or {}).get("severity") or c.severity))
    known = {c.index for c in candidates}
    for index, verdict in sorted(verdicts.items()):
        if index in known or not verdict.get("is_swear") or not 0 <= index < len(words):
            continue
        if words[index].confidence >= SWEAR_CONFIDENCE:
            counted.append((index, verdict.get("severity", "mild")))
    return [(i, s if s in DEDUCT else "mild") for i, s in sorted(counted)]


def masked_text(text: str, words: list[Heard], swears: Iterable[int]) -> str:
    """The turn's text with each counted swear word masked in place (same length)."""
    out = text
    for i in swears:
        w = words[i]
        out = out[: w.char_start] + mask(out[w.char_start : w.char_end]) + out[w.char_end :]
    return out


def swear_lines(
    words: list[Heard],
    counted: list[tuple[int, str]],
    texts: dict[int, str],
    candidates: Iterable[Candidate] = (),
) -> list[Swear]:
    """Where each counted swear word (or phrase: up to its last word) is, in UTF-16 like corrections."""
    last = {c.index: c.last for c in candidates}
    lines = []
    for i, severity in counted:
        w = words[i]
        end = words[max(last.get(i, i), i)]
        text = texts.get(w.turn, "")
        lines.append(
            Swear(
                turn=w.turn,
                start=utf16_index(text, w.char_start),
                end=utf16_index(text, end.char_end),
                severity=severity,
                points=DEDUCT[severity],
            )
        )
    return lines


def deduction(counted: list[tuple[int, str]]) -> float:
    return round(sum(DEDUCT[s] for _, s in counted), 1)


def non_english_spans(words: list[Heard], turn: int) -> tuple[tuple[int, int], ...]:
    """Stretches (ms) of one turn heard as not English, for the pronunciation scorer to leave out."""
    spans: list[list[int]] = []
    for w in words:
        if w.turn != turn or w.lang == "en" or w.start_ms is None or w.end_ms is None:
            continue
        if spans and w.start_ms - spans[-1][1] < SPAN_JOIN_MS:
            spans[-1][1] = w.end_ms
        else:
            spans.append([w.start_ms, w.end_ms])
    return tuple((a, b) for a, b in spans)


def _turn_facts(words: list[Heard], turn: int, duration_ms: int) -> tuple[float, float, list[Pause]]:
    """(speaking ms, English speaking ms, long pauses) of one turn; without timings, its recorded length."""
    mine = [w for w in words if w.turn == turn]
    timed = [w for w in mine if w.start_ms is not None and w.end_ms is not None]
    if not timed:
        english = duration_ms if mine and sum(w.lang == "en" for w in mine) * 2 >= len(mine) else 0
        return float(duration_ms), float(english), []
    total = timed[-1].end_ms - timed[0].start_ms
    other = sum(b - a for a, b in non_english_spans(timed, turn))
    pauses = [
        Pause(turn=turn, after_word=i, seconds=round((nxt.start_ms - w.end_ms) / 1000, 1))
        for i, (w, nxt) in enumerate(zip(timed, timed[1:], strict=False))
        if nxt.start_ms - w.end_ms >= LONG_PAUSE_MS
    ]
    return float(total), float(max(total - other, 0)), pauses


def facts(words: list[Heard], durations: dict[int, int]) -> Facts:
    """Words a minute count English words over English speaking time only (Kazakh / Russian stretches out)."""
    total_ms = english_ms = 0.0
    pauses: list[Pause] = []
    for turn, duration in durations.items():
        t, e, p = _turn_facts(words, turn, duration)
        total_ms, english_ms, pauses = total_ms + t, english_ms + e, pauses + p
    english = sum(w.lang == "en" for w in words)
    return Facts(
        seconds=round(total_ms / 1000, 1),
        words=len(words),
        english_words=english,
        wpm=round(english / english_ms * 60_000) if english_ms > 0 else 0,
        english_share=round(100 * english / len(words)) if words else 0,
        long_pauses=pauses,
    )


def heard_for_report(words: list[Heard], turn: int, swears: set[int]) -> list[HeardWord]:
    return [
        HeardWord(
            text=mask(w.text) if i in swears else w.text,
            lang=w.lang,
            start=w.start_ms,
            end=w.end_ms,
            swear=i in swears,
        )
        for i, w in enumerate(words)
        if w.turn == turn
    ]


def split_boxes(areas: list[Area]) -> tuple[list[str], list[str]]:
    """(nicely done best first, to improve weakest first) over the scored skills (owner's rule 3, 11 Dec)."""
    shares = {a.id: share for a in areas if (share := area_share(a)) is not None}
    order = sorted(shares, key=lambda k: (shares[k], TIE_PRIORITY.index(k) if k in TIE_PRIORITY else 99))
    improve = [k for k in order if shares[k] < WEAK_SHARE - 1e-9]
    done = [k for k in order if shares[k] >= EXCELLENT_SHARE - 1e-9]
    for k in order:
        if k in improve or k in done:
            continue
        (improve if len(improve) < IMPROVE_AT_MOST else done).append(k)
    return sorted(done, key=lambda k: -shares[k]), sorted(improve, key=lambda k: shares[k])


def same_word(quoted: str, heard: str) -> bool:
    """The grader's quote of a word and the heard word, ignoring case, punctuation and masking stars."""
    strip = lambda s: re.sub(r"[^\w*]", "", s.lower())  # noqa: E731
    q, h = strip(quoted), strip(heard)
    if not q or not h or len(q) != len(h):
        return False
    return all(a == b or a == "*" for a, b in zip(q, h, strict=True))


def tagged_transcript(words: list[Heard]) -> str:
    """The transcript as the grader reads it: non-English words tagged [ru] / [kk], turns on their own
    lines."""
    lines: dict[int, list[str]] = {}
    for w in words:
        lines.setdefault(w.turn, []).append(f"{w.text}[{w.lang}]" if w.lang != "en" else w.text)
    return "\n".join(" ".join(ws) for ws in lines.values())


def numbered_words(words: list[Heard], cap: int = 40) -> str:
    """Every word with its index (`3:want`), so the grader cites the right one."""
    return " ".join(f"{i}:{w.text[:cap]}" for i, w in enumerate(words))
