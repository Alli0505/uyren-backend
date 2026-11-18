"""Speaking-task rows shaped like the live tilmate API (checked 18 Nov 2026)."""


def task(
    task_id: str,
    level: str = "A1",
    type_: str = "at_a_place",
    type_ord: int = 3,
    theme: str = "Food & drink",
    **extra,
):
    row = {
        "id": task_id,
        "level": level,
        "level_ord": ["A1", "A2", "B1", "B2", "C1"].index(level) + 1,
        "type": type_,
        "type_ord": type_ord,
        "type_name_en": "At a place",
        "type_name_ru": "В городе: ситуация",
        "type_name_kk": "Қалада: жағдаят",
        "instruction_en": "Read the card. Say everything to the person in one turn: they do not answer.",
        "instruction_ru": "Прочитайте карточку и скажите всё собеседнику за один раз — он не отвечает.",
        "instruction_kk": "Карточканы оқып, әңгімелесушіге бәрін бір рет айтыңыз — ол жауап бермейді.",
        "theme": theme,
        "title_en": f"Title of {task_id}",
        "situation_en": "You are at a café with a friend. Your friend does not eat meat.",
        "card_en": ["MAIN DISHES: plov 2,900 tenge · manti (5) 2,600 tenge", "DRINKS: green tea 1,200 tenge"],
        "card_format": "list",
        "points_en": [
            "say hello",
            "order a main dish and a drink for you",
            "ask for the bill and say thank you",
        ],
        "speak_min_s": 45,
        "speak_max_s": 60,
        "prep_s": 60,
        "summary_ru": None,
        "summary_kk": None,
        "model_answer": None,
        "people": None,
        "places": None,
        "status": "draft",
        "version": "v1",
    }
    row.update(extra)
    return row
