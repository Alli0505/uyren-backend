"""A clip or text as the app's mission screen shows it (docs/listening-reading-v1.md)."""

from typing import Any

from app.modules.library.models import LibraryItem


def _str(value: object) -> str:
    return value if isinstance(value, str) else ""


def question_mode(question: dict[str, Any]) -> str:
    return "type" if question.get("answer_mode") == "type" else "choice"


def _question(q: dict[str, Any]) -> dict[str, Any]:
    title_ru = _str(q.get("type_title_ru"))
    view: dict[str, Any] = {
        "q_no": q.get("q_no"),
        "type": q.get("type"),
        "type_title_kk": _str(q.get("type_title_kk")) or title_ru,
        "type_title_ru": title_ru,
        "prompt": _str(q.get("prompt")),
        "mode": question_mode(q),
        "options": [
            {
                "text": _str(o.get("text")),
                "correct": o.get("is_correct") is True,
                "explanation_ru": _str(o.get("explanation_ru")),
            }
            for o in q.get("options") or []
        ],
        "accepted": [a for a in q.get("accepted") or [] if isinstance(a, str)],
        "explanation_ru": _str(q.get("explanation_ru")),
        "evidence": _str(q.get("evidence")),
    }
    for key in ("evidence_line", "ev_start", "ev_end"):
        if isinstance(q.get(key), int):
            view[key] = q[key]
    return view


def item_view(item: LibraryItem) -> dict[str, Any]:
    p = item.payload
    title_ru = _str(p.get("title_ru")) or _str(p.get("title_en"))
    view: dict[str, Any] = {
        "source": item.source,
        "id": item.id,
        "level": item.level,
        "genre": p.get("genre"),
        "title_en": _str(p.get("title_en")),
        "title_kk": _str(p.get("title_kk")) or title_ru,
        "title_ru": title_ru,
        "questions": [_question(q) for q in p.get("questions") or [] if isinstance(q, dict)],
    }
    if item.source == "listening":
        view["audio_url"] = _str(p.get("audio_url"))
        view["lines"] = [
            {k: line.get(k) for k in ("n", "name", "text", "start_ms", "end_ms")}
            for line in p.get("lines") or []
        ]
    else:
        view["text_en"] = _str(p.get("text_en"))
        view["instruction"] = p.get("instruction")
        view["texts"] = [
            {"key": _str(t.get("key")), "text": _str(t.get("text"))} for t in p.get("texts") or []
        ]
    return view
