"""One tilmate grammar exercise: what the app is sent, and how an answer is marked (docs/practice-v1.md).

Every exercise is markable without AI. `answer_mode` says how it is answered: `choice` (pick an option),
`tap` (tap the word with the mistake) or `type` (write the missing form). Kazakh text is offered only when the
item is `kk_ready`; otherwise the app shows the Russian variant and answers are marked against it.

The English variant (`en`) is the base exercise (the same prompt, options and accepted answers as `ru`)
without the Russian help: title, instruction, explanations and rules are there only when tilmate has them
in English (`*_en`), else null. An `en` answer is marked against the base.
"""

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


def _options(payload: dict[str, Any], lang: Lang) -> list[dict[str, Any]]:
    raw = (payload.get("options_kk") if lang == "kk" else None) or payload.get("options") or []
    return [
        {
            "text": str(o.get("text") or ""),
            "correct": bool(o.get("is_correct")),
            "explanation": _help(o, "explanation", lang),
            "rule": _help(o, "rule", lang),
        }
        for o in raw
    ]


def _accepted(payload: dict[str, Any], lang: Lang) -> list[str]:
    own = payload.get("accepted_kk") if lang == "kk" else None
    answer = payload.get("answer_kk") if lang == "kk" else None
    values = [*(own or payload.get("accepted") or []), answer or payload.get("answer") or ""]
    return list(dict.fromkeys(v for v in values if v))


def _variant(payload: dict[str, Any], lang: Lang) -> dict[str, Any]:
    return {
        "title": _text(payload, "format_title", lang) or "",
        "prompt": (payload.get("prompt_kk") if lang == "kk" else None) or payload.get("prompt") or "",
        "instruction": _text(payload, "instruction", lang),
        "options": _options(payload, lang),
        "accepted": _accepted(payload, lang),
        "explanation": _text(payload, "explanation", lang),
        "rule": _text(payload, "rule", lang),
    }


def exercise_view(item_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    mode = _mode(payload)
    view: dict[str, Any] = {
        "id": item_id,
        "format": payload.get("format") or "",
        "mode": mode,
        "correct_sentence": payload.get("correct_sentence"),
        "en": _variant(payload, "en"),
        "ru": _variant(payload, "ru"),
        "kk": _variant(payload, "kk") if _kk_ready(payload) else None,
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
