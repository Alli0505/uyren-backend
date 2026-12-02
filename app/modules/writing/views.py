"""What the app gets for a writing task (docs/writing-v1.md): the card, and the model answer once earned."""

from typing import Any

from app.modules.content.writing_models import WritingTask
from app.modules.writing.models import WritingAttempt

CARD_FIELDS = (
    "id",
    "level",
    "type",
    "type_kk",
    "type_ru",
    "title_en",
    "prompt_en",
    "points_en",
    "reader",
    "register",
    "conventions_en",
    "words_min",
    "words_max",
    "summary_kk",
    "summary_ru",
    "phrases",
)


def task_card(task: WritingTask) -> dict[str, Any]:
    return {field: task.payload.get(field) for field in CARD_FIELDS}


def model_text(task: WritingTask) -> str | None:
    """tilmate's model answer (`writing_models.model_answer`)."""
    text = (task.model or {}).get("model_answer")
    return text if isinstance(text, str) and text else None


def model_view(task: WritingTask) -> dict[str, Any] | None:
    """The model answer for the app: text and the notes on how it is built, per language
    (tilmate sends `model_notes: [{kk, ru}]`)."""
    text = model_text(task)
    if text is None:
        return None
    notes = [n for n in (task.model or {}).get("model_notes") or [] if isinstance(n, dict)]
    return {
        "text_en": text,
        "notes_kk": [str(n.get("kk") or n.get("ru") or "") for n in notes],
        "notes_ru": [str(n.get("ru") or "") for n in notes],
    }


def attempt_summary(attempt: WritingAttempt) -> dict[str, Any]:
    return {
        "id": str(attempt.id),
        "status": attempt.status,
        "total": attempt.total,
        "band": attempt.band,
        "created_at": attempt.created_at.isoformat(),
    }
