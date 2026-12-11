"""Swear words in Speaking transcripts and Writing texts (EN / RU / KK), from the owner's master list.

Port of the speaking tool's `check_profanity.py` (owner, 11 Dec 2026). The list is `data/profanity_list.tsv`
(146 rows, the owner reviews it; a row with `owner_ok` ✗ is off). Layer 1 of 2: this check is free and always
gives the same answer; the grader model is layer 2 and decides every row whose `status` is `context` (words
that are ordinary too: *блин*, *кот*, *Dick*).

Look-alikes are protected by each row's match rule (`ass` whole-word only, so *class* never matches). Masked
(`f**k`, `с*ка`), digit (`sh1t`), stretched (`fuuuck`), spelled-out (`с.у.к.а`) and mixed-script (`xyй`) forms
are caught by rule, not listed.
"""

import csv
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

LIST = Path(__file__).parent / "data" / "profanity_list.tsv"
SEVERITIES = ("mild", "obscene", "abuse")
AUTO, MODEL = "auto", "model"

_LEET = str.maketrans({"0": "o", "1": "i", "3": "e", "4": "a", "5": "s", "@": "a", "$": "s", "!": "i"})
# Latin letters that look like Cyrillic ones (used only inside a mixed-script word)
_LAT2CYR = str.maketrans("aeopcxykmtbhz", "аеорсхукмтвнз")
_CYR = re.compile(r"[а-яёәғқңөұүһі]")
_LAT = re.compile(r"[a-z]")
_TOKEN = re.compile(r"[^\W_]+(?:[*#@$!][^\W_]*)*|[*#]+[^\W_]+", re.UNICODE)
_SPELLED = re.compile(r"(?<![^\W_])(?:[^\W\d_][.\-_ ]){2,}[^\W\d_](?![^\W_])", re.UNICODE)
_MASK_CHARS = re.compile(r"[*#]")
_OFF = ("✗", "x", "X")


@dataclass(frozen=True)
class Hit:
    id: str
    lang: str
    severity: str
    decide: str  # AUTO = counted as found; MODEL = an ordinary word too, the grader decides
    start: int  # character offsets into the text as given
    end: int
    text: str


def _norm(text: str) -> str:
    """Lowercase one character at a time, keeping the length ("İ".lower() is two characters), so offsets into
    the normalised text are offsets into the original."""
    return "".join(low if len(low := c.lower()) == 1 else c for c in text).replace("ё", "е")


def _forms(token: str) -> set[str]:
    """Spellings of one word to test: as written, de-leeted, stretched letters collapsed, one script."""
    t = _norm(token)
    out = {t}
    if _CYR.search(t) and _LAT.search(t):
        out.add(t.translate(_LAT2CYR))
    if not _CYR.search(t):
        out.add(t.translate(_LEET))
    for f in list(out):
        out.add(re.sub(r"(.)\1{2,}", r"\1", f))  # fuuuuck -> fuck
        out.add(re.sub(r"(.)\1+", r"\1", f))  # сууука -> сука
    return out


def _split(cell: str) -> list[str]:
    return [_norm(w.strip()) for w in cell.split(",") if w.strip()]


def _phrase_rx(phrase: str) -> re.Pattern[str]:
    parts = re.split(r"[\s\-]+", phrase)
    return re.compile(r"(?<![^\W_])" + r"[\s\-]+".join(re.escape(p) for p in parts) + r"(?![^\W_])")


class _Row:
    def __init__(self, d: dict[str, str]) -> None:
        self.id, self.lang, self.severity = d["id"], d["lang"], d["severity"]
        self.match = d["match"]
        self.decide = MODEL if d["status"] == "context" else AUTO
        word = d["word"]
        self.words = _split(word.split(":", 1)[1] if ":" in word else word)  # "сігу: сігейін, сіктір"
        self.also = _split(d["also_written"])
        self.nots = _split(d["not_these"])
        pattern = d["pattern"].strip()
        if self.match in ("whole", "phrase"):
            self.rx = None
        elif self.match == "regex":
            self.rx = re.compile(pattern)
        else:
            body = pattern or "|".join(re.escape(w) for w in self.words)
            self.rx = re.compile(("^(?:%s)" if self.match == "start" else "(?:%s)") % body)
        self.single_also = {a for a in self.also if " " not in a}
        listed = (self.words if self.match == "phrase" else []) + self.also
        self.phrase_rx = [_phrase_rx(p) for p in listed if " " in p or "-" in p]

    def hit_token(self, forms: set[str]) -> bool:
        if any(f.startswith(n) for f in forms for n in self.nots):
            return False
        for f in forms:
            if f in self.single_also or (self.match == "whole" and f in self.words):
                return True
            if self.rx is not None and self.rx.search(f):
                return True
        return False

    def masked(self, token: str) -> bool:
        """f**k, б***ь, с*ка: the same length and the same visible letters as a listed word."""
        t = _norm(token)
        if not _MASK_CHARS.search(t) or len(t) < 3 or self.decide == MODEL:
            return False
        if sum(c not in "*#" for c in t) < 2:
            return False
        rx = re.compile("^" + "".join("." if c in "*#" else re.escape(c) for c in t) + "$")
        return any(rx.match(w) for w in self.words + list(self.single_also))


@lru_cache(maxsize=1)
def rows() -> tuple[_Row, ...]:
    with LIST.open(encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f, delimiter="\t")
        return tuple(_Row(d) for d in reader if d["owner_ok"].strip() not in _OFF)


def check(text: str) -> list[Hit]:
    """Every swear word in `text`, in order; overlapping finds are kept once (phrases first)."""
    table = rows()
    text = text or ""
    low = _norm(text)
    hits: list[Hit] = []
    taken: list[tuple[int, int]] = []

    def put(row: _Row, start: int, end: int) -> None:
        if any(start < te and ts < end for ts, te in taken):
            return
        taken.append((start, end))
        hits.append(Hit(row.id, row.lang, row.severity, row.decide, start, end, text[start:end]))

    for row in table:  # 1. phrases (spaces / hyphens as written)
        for rx in row.phrase_rx:
            for m in rx.finditer(low):
                put(row, m.start(), m.end())
    for m in _SPELLED.finditer(low):  # 2. spelled out: с.у.к.а, f-u-c-k, f u c k
        joined = re.sub(r"[.\-_ ]", "", m.group())
        if " " in m.group() and len(joined) < 4:
            continue
        forms = _forms(joined)
        row = next((r for r in table if r.decide == AUTO and r.hit_token(forms)), None)
        if row is not None:
            put(row, m.start(), m.end())
    for m in _TOKEN.finditer(low):  # 3. single words
        token = m.group()
        forms = set() if _MASK_CHARS.search(token) else _forms(token)
        row = next((r for r in table if (forms and r.hit_token(forms)) or r.masked(token)), None)
        if row is not None:
            put(row, m.start(), m.end())
    return sorted(hits, key=lambda h: h.start)


def contains_profanity(text: str) -> bool:
    """True when the list alone is sure (`auto` rows): words that are ordinary too never count here."""
    return any(h.decide == AUTO for h in check(text))


def mask(word: str) -> str:
    """The first letter, then one star per letter: the same length, so positions in the text still hold."""
    return "".join(c if i == 0 or not c.isalnum() else "*" for i, c in enumerate(word))
