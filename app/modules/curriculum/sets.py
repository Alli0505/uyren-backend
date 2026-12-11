"""Daily sets (docs/daily-sets-v1.md): a level's path as up to 30 sets of ten missions,
`Listen — Read · Speak · Write — Read · Speak · Write — Read · Speak · Write`.

Each set is one listening clip, named after it. Reading texts, speaking tasks and writing tasks go to the
set they fit best (shared theme words, weighted by rarity, and closeness of theme), keeping each kind's types
in proportion; the rest are left out. Pure and deterministic: the same input always gives the same plan, ties
go to the smallest id.
"""

import math
from collections import Counter, defaultdict
from dataclasses import dataclass
from itertools import permutations

from app.modules.curriculum.builder import MissionPlan, UnitPlan

SETS_PER_LEVEL = 30
PER_KIND = 3
# Word lists every text shares; they say nothing about what a text is about.
GENERAL_LISTS = ("Small words", "General words", "Common verbs", "Describing words")
LISTENING, READING, SPEAKING, WRITING = "listening", "reading", "task", "writing"
# The order kinds are placed in: each fits against the clip and what is already in the set.
PLACED_KINDS = (READING, SPEAKING, WRITING)
THEME_WEIGHT = 2.0
OWN_THEME = 1.0
SET_WEIGHT = 0.5
TITLE_MAX = 64


@dataclass(frozen=True)
class SetItem:
    """A clip, text, speaking task or writing task, with the stems of its English words."""

    kind: str  # listening | reading | task | writing
    item_id: str
    level: str
    kind_type: str  # the type kept in proportion: speaking type, writing type, reading genre
    stems: frozenset[str]
    theme: str | None = None  # a speaking task's own theme
    title: str = ""
    type_ord: int = 0


class _Fit:
    """Fit between two items of one level."""

    def __init__(self, items: list[SetItem], vocab: dict[str, frozenset[str]]) -> None:
        themes = {name: words for name, words in vocab.items() if name not in GENERAL_LISTS}
        known = frozenset().union(*themes.values()) if themes else frozenset()
        self._profile = {item.item_id: item.stems & known for item in items}
        df = Counter(stem for profile in self._profile.values() for stem in profile)
        total = len(items)
        self._idf = {stem: math.log((1 + total) / (1 + n)) for stem, n in df.items()}
        names = sorted(themes)
        self._themes = {item.item_id: self._theme_vector(item, names, themes) for item in items}

    def _theme_vector(
        self, item: SetItem, names: list[str], themes: dict[str, frozenset[str]]
    ) -> tuple[float, ...]:
        profile = self._profile[item.item_id]
        size = len(profile)
        return tuple(
            (len(profile & themes[name]) / size if size else 0.0) + (OWN_THEME if item.theme == name else 0.0)
            for name in names
        )

    def __call__(self, a: SetItem, b: SetItem) -> float:
        shared = self._profile[a.item_id] & self._profile[b.item_id]
        words = sum(self._idf[stem] for stem in shared)
        return words + THEME_WEIGHT * _cosine(self._themes[a.item_id], self._themes[b.item_id])


def _cosine(a: tuple[float, ...], b: tuple[float, ...]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    norm = math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b))
    return dot / norm if norm else 0.0


def _quotas(items: list[SetItem], slots: int) -> dict[str, int]:
    """How many of each type: a largest-remainder share of the slots (or of every item, when fewer)."""
    counts = Counter(item.kind_type for item in items)
    total = min(slots, len(items))
    exact = {kind: total * n / len(items) for kind, n in counts.items()}
    quotas = {kind: math.floor(share) for kind, share in exact.items()}
    left = total - sum(quotas.values())
    by_remainder = sorted(exact, key=lambda kind: (-(exact[kind] - quotas[kind]), kind))
    for kind in by_remainder[:left]:
        quotas[kind] += 1
    return quotas


def _place(sets: list[list[SetItem]], items: list[SetItem], fit: _Fit) -> list[list[SetItem]]:
    """Fills each set's three places of one kind, best fits first. Returns what each set got."""

    def score(members: list[SetItem], item: SetItem) -> float:
        clip, placed = members[0], members[1:]
        together = sum(fit(item, other) for other in placed) / len(placed) if placed else 0.0
        return fit(item, clip) + SET_WEIGHT * together

    pairs = sorted(
        ((score(members, item), index, item) for index, members in enumerate(sets) for item in items),
        key=lambda pair: (-pair[0], pair[1], pair[2].item_id),
    )
    quotas = _quotas(items, PER_KIND * len(sets))
    got: list[list[SetItem]] = [[] for _ in sets]
    used: set[str] = set()
    for _, index, item in pairs:
        if len(got[index]) < PER_KIND and item.item_id not in used and quotas.get(item.kind_type, 0) > 0:
            got[index].append(item)
            used.add(item.item_id)
            quotas[item.kind_type] -= 1
    return got


def _rounds(
    readings: list[SetItem], speaking: list[SetItem], writing: list[SetItem], fit: _Fit
) -> list[list[SetItem]]:
    """Pairs the set's texts, writing and speaking tasks into rounds: the pairing that fits best overall.
    A round goes read, write, speak: the learner writes about the text first, then says it aloud."""
    readings = sorted(readings, key=lambda i: i.item_id)

    def total(spoken: tuple[SetItem, ...], written: tuple[SetItem, ...]) -> float:
        score = sum(fit(r, w) for r, w in zip(readings, written, strict=False))
        return score + sum(fit(w, s) for w, s in zip(written, spoken, strict=False))

    options = [
        (s, w)
        for s in permutations(sorted(speaking, key=lambda i: i.item_id))
        for w in permutations(sorted(writing, key=lambda i: i.item_id))
    ]
    best_s, best_w = max(options, key=lambda option: total(*option))
    return [[kind[i] for kind in (readings, best_w, best_s) if i < len(kind)] for i in range(PER_KIND)]


def _mission(item: SetItem) -> MissionPlan:
    if item.kind == SPEAKING:
        return MissionPlan(item.item_id, item.type_ord, SPEAKING)
    if item.kind == WRITING:
        return MissionPlan(None, 0, WRITING, writing_id=item.item_id)
    return MissionPlan(None, 0, item.kind, library_id=item.item_id)


def build_sets(level: str, items: list[SetItem], vocab: dict[str, frozenset[str]]) -> list[UnitPlan]:
    """The level's sets, one per live clip (in id order, at most 30). `vocab`: its theme word lists."""
    mine = sorted((i for i in items if i.level == level), key=lambda i: (i.kind, i.item_id))
    by_kind: dict[str, list[SetItem]] = defaultdict(list)
    for item in mine:
        by_kind[item.kind].append(item)
    clips = by_kind[LISTENING][:SETS_PER_LEVEL]
    if not clips:
        return []
    fit = _Fit(mine, vocab)
    sets: list[list[SetItem]] = [[clip] for clip in clips]
    placed: dict[str, list[list[SetItem]]] = {}
    for kind in PLACED_KINDS:
        placed[kind] = _place(sets, by_kind[kind], fit)
        sets = [members + got for members, got in zip(sets, placed[kind], strict=True)]
    plans: list[UnitPlan] = []
    for index, clip in enumerate(clips):
        rounds = _rounds(placed[READING][index], placed[SPEAKING][index], placed[WRITING][index], fit)
        missions = (_mission(clip), *(_mission(item) for round_ in rounds for item in round_))
        title = (clip.title or clip.item_id)[:TITLE_MAX]
        plans.append(UnitPlan(level, index + 1, title, title, title, "", "", missions))
    return plans
