"""The placement call: five questions with Dana, one per level, from easy to hard (docs/placement-v1.md)."""

from app.modules.mission.script import (
    DIALOGUE_INSTRUCTION_KK,
    DIALOGUE_INSTRUCTION_RU,
    PLACEMENT_REF,
    PLACEMENT_TASK_ID,
    Card,
    MissionScript,
    Point,
)

__all__ = ["PLACEMENT_REF", "PLACEMENT_TASK_ID", "QUESTIONS", "placement_script"]

# (point id, level, what Dana asks, English words needed to pass)
QUESTIONS: tuple[tuple[str, str, str, int], ...] = (
    ("p1", "A1", "Tell me your name and where you are from.", 3),
    ("p2", "A2", "What do you usually do at the weekend?", 6),
    ("p3", "B1", "Tell me about a trip or a day you remember well. What happened?", 10),
    ("p4", "B2", "Some people say phones make us less social. Do you agree? Why?", 15),
    (
        "p5",
        "C1",
        "If you could change one thing about schools in Kazakhstan, what would it be and how would it work?",
        20,
    ),
)

TITLE = "Level check"
SITUATION = "Dana asks five questions, from easy to hard. Answer in English as fully as you can."
# What Dana says herself, in the first person.
OPENING_GUIDE = "I'll ask five questions, from easy to hard. Answer in English as fully as you can."


def placement_script() -> MissionScript:
    points = tuple(Point(pid, f"{level} question", ask) for pid, level, ask, _ in QUESTIONS)
    return MissionScript(
        ref=PLACEMENT_REF,
        task_id=PLACEMENT_TASK_ID,
        curriculum_mission_id=None,
        level="A1",
        title=TITLE,
        type_name_kk="Деңгейді тексеру",
        type_name_ru="Проверка уровня",
        type_name_en="Level check",
        instruction_kk=DIALOGUE_INSTRUCTION_KK,
        instruction_ru=DIALOGUE_INSTRUCTION_RU,
        opening=f"Hi, I'm Dana. Let's find your level. {OPENING_GUIDE} {points[0].ask}",
        closing="Thank you! That's all. Let's see your level.",
        card=Card(TITLE, SITUATION, tuple(ask for _, _, ask, _ in QUESTIONS), "list"),
        points=points,
        min_words=1,
        answer_advances=True,
    )
