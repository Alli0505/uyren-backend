"""Exercise payloads shaped like tilmate grammar_items rows (trimmed copies of real dev-DB rows)."""

from typing import Any


def _opt(text: str, correct: bool, why: str | None = None, lang: str = "ru") -> dict[str, Any]:
    return {"text": text, "is_correct": correct, f"explanation_{lang}": why, f"rule_{lang}": why and "rule"}


GAP_CHOICE: dict[str, Any] = {
    "id": "G-B2-20-gc-0001",
    "topic_id": "G-B2-20",
    "level": "B2",
    "format": "gap_choice",
    "answer_mode": "choice",
    "offered": True,
    "kk_ready": True,
    "difficulty": 2,
    "format_title_ru": "Выберите слово для пропуска",
    "format_title_kk": "Бос орынға сөз таңдаңыз",
    "prompt": "The cake ___ by Grandma is delicious.",
    "prompt_kk": None,
    "instruction_ru": None,
    "instruction_kk": None,
    "answer": "baked",
    "answer_kk": None,
    "accepted": ["baked"],
    "accepted_kk": None,
    "options": [_opt("baked", True), _opt("baking", False, "Нужна третья форма"), _opt("bake", False, "Нет")],
    "options_kk": [
        _opt("baked", True, lang="kk"),
        _opt("baking", False, "Үшінші түр керек", lang="kk"),
        _opt("bake", False, "Жоқ", lang="kk"),
    ],
    "explanation_ru": None,
    "explanation_kk": None,
    "rule_ru": None,
    "rule_kk": None,
    "correct_sentence": None,
}

EN_TO_RU: dict[str, Any] = {
    **GAP_CHOICE,
    "id": "G-B2-21-e2r-0001",
    "format": "en_to_ru",
    "prompt": "Translated into many languages, the book is popular everywhere.",
    "answer": "Переведённая на многие языки, книга популярна везде.",
    "answer_kk": "Көп тілге аударылған кітап барлық жерде танымал.",
    "accepted": ["Переведённая на многие языки, книга популярна везде."],
    "accepted_kk": ["Көп тілге аударылған кітап барлық жерде танымал."],
    "options": [
        _opt("Переведённая на многие языки, книга популярна везде.", True),
        _opt("Переведённая на многие языки, книга была популярна везде.", False, "Время не то"),
    ],
    "options_kk": [
        _opt("Көп тілге аударылған кітап барлық жерде танымал.", True, lang="kk"),
        _opt("Көп тілге аударылған кітап бұрын танымал болды.", False, "Шақ басқа", lang="kk"),
    ],
}

NOT_KK_READY: dict[str, Any] = {**EN_TO_RU, "id": "G-A1-01-e2r-0009", "kk_ready": False, "options_kk": []}

FIND_MISTAKE: dict[str, Any] = {
    **GAP_CHOICE,
    "id": "G-B2-21-fm-0001",
    "topic_id": "G-B2-21",
    "format": "find_mistake",
    "answer_mode": "tap",
    "prompt": "Translate into many languages, the book is popular everywhere.",
    "answer": "Translate",
    "accepted": ["Translate"],
    "options": [],
    "options_kk": [],
    "tap_index": 0,
    "tap_char_start": 0,
    "tap_char_end": 9,
    "explanation_ru": "Здесь ошибка: Translate. Правильно: Translated",
    "explanation_kk": "Қате: Translate. Дұрысы: Translated",
    "correct_sentence": "Translated into many languages, the book is popular everywhere.",
}

TYPE_FORM: dict[str, Any] = {
    **GAP_CHOICE,
    "id": "G-B2-20-tf-0017",
    "format": "type_form",
    "answer_mode": "type",
    "prompt": "The kids ___ (be going to) in the lake are having fun.",
    "instruction_ru": "Дети, плавающие в озере, весело проводят время.",
    "instruction_kk": "Көлде шомылып жүрген балалар көңіл көтеріп жатыр.",
    "answer": "I'm going",
    "accepted": ["I'm going", "I am going"],
    "options": [],
    "options_kk": [],
}
