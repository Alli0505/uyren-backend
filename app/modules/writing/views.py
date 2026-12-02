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


def model_view(task: WritingTask) -> dict[str, Any] | None:
    if not task.model:
        return None
    return {key: task.model.get(key) for key in ("text_en", "notes_kk", "notes_ru")}


def attempt_summary(attempt: WritingAttempt) -> dict[str, Any]:
    return {
        "id": str(attempt.id),
        "status": attempt.status,
        "total": attempt.total,
        "band": attempt.band,
        "created_at": attempt.created_at.isoformat(),
    }
