"""One tilmate grammar exercise: what the app is sent, and how an answer is marked (docs/practice-v1.md).

Every exercise is markable without AI. `answer_mode` says how it is answered: `choice` (pick an option),
`tap` (tap the word with the mistake) or `type` (write the missing form). Kazakh text is offered only when the
item is `kk_ready`; otherwise the app shows the Russian variant and answers are marked against it.

The English variant (`en`) is the base exercise (the same prompt, options and accepted answers as `ru`)
without the Russian help: title, instruction, explanations and rules are there only when tilmate has them
in English (`*_en`), else null. An `en` answer is marked against the base.
"""

import random
import re
from typing import Any, Literal

Lang = Literal["en", "kk", "ru"]
DEFAULT_LANG: Lang = "en"
Mode = Literal["choice", "tap", "type"]
_SPACES = re.compile(r"\s+")
_EDGE_PUNCT = re.compile(r"^[^\w']+|[^\w']+$")


def normalise(text: str) -> str:
    """Trimmed, single-spaced, case-folded, with curly apostrophes made straight."""
    text = text.replace("’", "'").replace("‘", "'")
    return _SPACES.sub(" ", text).strip().casefold()


def _mode(payload: dict[str, Any]) -> Mode:
    mode = payload.get("answer_mode")
    return mode if mode in ("tap", "type") else "choice"


def _kk_ready(payload: dict[str, Any]) -> bool:
    return bool(payload.get("kk_ready"))


def _lang(payload: dict[str, Any], lang: Lang) -> Lang:
    return "kk" if lang == "kk" and _kk_ready(payload) else "ru"


def _text(payload: dict[str, Any], key: str, lang: Lang) -> str | None:
    """The kk field when there is one, else the base (ru/en) field. English: only real English, or None."""
    if lang == "en":
        return payload.get(f"{key}_en") or None
    value = payload.get(f"{key}_{lang}") if lang == "kk" else None
    return value if value else payload.get(f"{key}_ru", payload.get(key))


def _help(option: dict[str, Any], key: str, lang: Lang) -> str | None:
    if lang == "en":
        return option.get(f"{key}_en") or None
    return option.get(f"{key}_{lang}") or option.get(f"{key}_ru")


_JUDGE_ORDER = {"correct": 0, "incorrect": 1}


def _ordered(
    options: list[dict[str, Any]], payload: dict[str, Any], seed: str | None
) -> list[dict[str, Any]]:
    """tilmate lists the right option first in every item, so the app is sent them shuffled: the same order
    for the same seed (one set), in every language. «Is it right?» always reads correct, then incorrect."""
    if payload.get("format") == "judge":
        return sorted(options, key=lambda o: _JUDGE_ORDER.get(normalise(o["text"]), 2))
    if seed is None:
        return options
    order = list(range(len(options)))
    random.Random(seed).shuffle(order)  # noqa: S311  (order only, not security)
    return [options[i] for i in order]


def _options(payload: dict[str, Any], lang: Lang, seed: str | None = None) -> list[dict[str, Any]]:
    raw = (payload.get("options_kk") if lang == "kk" else None) or payload.get("options") or []
    return _ordered(
        [
            {
                "text": str(o.get("text") or ""),
                "correct": bool(o.get("is_correct")),
                "explanation": _help(o, "explanation", lang),
                "rule": _help(o, "rule", lang),
            }
            for o in raw
        ],
        payload,
        seed,
    )


def _accepted(payload: dict[str, Any], lang: Lang) -> list[str]:
    own = payload.get("accepted_kk") if lang == "kk" else None
    answer = payload.get("answer_kk") if lang == "kk" else None
    values = [*(own or payload.get("accepted") or []), answer or payload.get("answer") or ""]
    return list(dict.fromkeys(v for v in values if v))


def _variant(payload: dict[str, Any], lang: Lang, seed: str | None = None) -> dict[str, Any]:
    return {
        "title": _text(payload, "format_title", lang) or "",
        "prompt": (payload.get("prompt_kk") if lang == "kk" else None) or payload.get("prompt") or "",
        "instruction": _text(payload, "instruction", lang),
        "options": _options(payload, lang, seed),
        "accepted": _accepted(payload, lang),
        "explanation": _text(payload, "explanation", lang),
        "rule": _text(payload, "rule", lang),
    }


def exercise_view(item_id: str, payload: dict[str, Any], seed: str | None = None) -> dict[str, Any]:
    """`seed` (the set's id) shuffles the options; the same seed gives the same order."""
    mode = _mode(payload)
    seed = None if seed is None else f"{seed}:{item_id}"
    view: dict[str, Any] = {
        "id": item_id,
        "format": payload.get("format") or "",
        "mode": mode,
        "correct_sentence": payload.get("correct_sentence"),
        "en": _variant(payload, "en", seed),
        "ru": _variant(payload, "ru", seed),
        "kk": _variant(payload, "kk", seed) if _kk_ready(payload) else None,
    }
    if mode == "tap":
        view["tap"] = {
            "index": payload.get("tap_index"),
            "start": payload.get("tap_char_start"),
            "end": payload.get("tap_char_end"),
        }
    return view


def is_correct(payload: dict[str, Any], lang: Lang, answer: str) -> bool:
    lang = _lang(payload, lang)
    given = normalise(answer)
    if not given:
        return False
    mode = _mode(payload)
    if mode == "choice":
        return any(o["correct"] and normalise(o["text"]) == given for o in _options(payload, lang))
    if mode == "tap":
        given = _EDGE_PUNCT.sub("", given)
        return any(_EDGE_PUNCT.sub("", normalise(a)) == given for a in _accepted(payload, lang))
    return any(normalise(a) == given for a in _accepted(payload, lang))
