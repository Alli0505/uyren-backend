from app.modules.mission.script import DIALOGUE_INSTRUCTION_KK, covers, script_from_task
from app.modules.speech.ports import Transcript
from tests.content.fixtures import task


def test_points_become_turns_with_polite_prompts():
    script = script_from_task(task("S-A1-PL-01", title_en="At the café"))

    assert [p.id for p in script.points] == ["p1", "p2", "p3"]
    assert script.points[0].goal == "say hello"
    assert script.points[0].ask == "Please say hello."
    assert script.points[1].ask == "Please order a main dish and a drink for you."


def test_question_points_are_asked_as_they_are():
    script = script_from_task(
        task("S-A1-AB-01", type_="about_me", points_en=["What is your name?", "where do you live?"])
    )

    assert [p.ask for p in script.points] == ["What is your name?", "Where do you live?"]


def test_opening_sets_the_scene_and_asks_the_first_point():
    script = script_from_task(task("S-A1-PL-01", title_en="At the café", situation_en="You are at a café."))

    assert script.opening == "At the café. You are at a café. Please say hello."
    assert "At the café" in script.closing


def test_the_card_and_instructions_travel_with_the_script():
    script = script_from_task(task("S-A1-PL-01", card_format="list"))

    assert script.card.lines[0].startswith("MAIN DISHES")
    assert script.card.format == "list"
    assert script.instruction_kk == DIALOGUE_INSTRUCTION_KK
    assert (
        "бір рет" not in script.instruction_kk
    )  # tilmate's "one turn, nobody answers" does not fit a dialogue
    assert script.type_name_kk == "Қалада: жағдаят"
    assert script.level == "A1" and script.task_id == "S-A1-PL-01"


def test_minimum_words_grow_with_the_level():
    assert [script_from_task(task("S-X", level=lv)).min_words for lv in ["A1", "A2", "B1", "B2", "C1"]] == [
        3,
        4,
        5,
        6,
        7,
    ]


def test_a_point_is_covered_by_enough_english_words():
    script = script_from_task(task("S-A1-PL-01"))
    english = lambda text: Transcript(text, {"en": 1.0})  # noqa: E731

    assert covers(script, english("Hello, nice to meet you"))
    assert not covers(script, english("Hello there"))
    assert not covers(script, Transcript("", {}))
    assert not covers(script, Transcript("сәлем қалыңыз қалай жақсы", {"kk": 1.0}))


def test_a_recorded_answer_uses_the_task_instruction_or_a_one_recording_fallback():
    from app.modules.mission.script import ANSWER_INSTRUCTION_RU

    with_own = script_from_task(task("S-A1-PL-01"))
    assert with_own.answer_instruction_kk == task("S-A1-PL-01")["instruction_kk"]

    without = script_from_task({**task("S-A1-PL-01"), "instruction_kk": "", "instruction_ru": None})
    assert without.answer_instruction_ru == ANSWER_INSTRUCTION_RU
