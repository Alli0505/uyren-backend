from app.modules.assessment.ports import GradeInput, TurnInput
from app.modules.assessment.stub import StubGrader
from app.modules.mission.script import script_from_task
from tests.content.fixtures import task


def turns(*specs):
    return [
        TurnInput(i, f"p{i}", text, {"en": 1.0} if en else {"kk": 1.0}, not en, covered, ms)
        for i, (text, en, covered, ms) in enumerate(specs, 1)
    ]


def grade(level, *specs):
    script = script_from_task(task("S-X", level=level))
    return StubGrader().grade(GradeInput(script=script, turns=turns(*specs), pronunciation=None))


def scores(result):
    return {a.id: a.score for a in result.areas}


def test_all_points_covered_at_a_natural_pace_scores_high():
    result = grade(
        "A1",
        ("Hello, nice to meet you", True, True, 3000),
        ("I would like plov and green tea please", True, True, 5000),
        ("Can I have the bill please, thank you", True, True, 5000),
    )

    s = scores(result)
    assert s["task"] == 1.5
    assert s["fluency"] >= 1.2
    assert s["language"] >= 1.2
    assert s["pronunciation"] is None


def test_missing_points_lower_the_task_score():
    result = grade(
        "A1",
        ("Hello, nice to meet you", True, True, 3000),
        ("um", True, False, 2000),
        ("ok", True, False, 1000),
    )

    assert scores(result)["task"] == 0.5


def test_slow_speech_lowers_fluency_and_rescue_turns_do_not_count():
    result = grade(
        "B1",
        ("I think so", True, True, 9000),
        ("мен білмеймін ештеңе", False, False, 4000),
        ("Yes", True, False, 6000),
    )

    assert scores(result)["fluency"] < 0.5


def test_notes_come_in_both_languages_and_there_are_no_invented_corrections():
    result = grade("A2", ("Hello, I am here today with my family", True, True, 4000))

    assert all(a.note_kk and a.note_ru for a in result.areas if not a.not_scored)
    assert result.corrections == [] and result.practise_words == []
    assert result.praise_kk and result.praise_ru


def test_the_task_note_says_all_done_only_when_every_point_is_covered():
    script = script_from_task(task("S-X", points_en=["a", "b", "c", "d", "e"]))
    four_of_five = [
        TurnInput(i, f"p{i}", "Hello there my good friend", {"en": 1.0}, False, i != 3, 3000)
        for i in range(1, 6)
    ]

    result = StubGrader().grade(GradeInput(script=script, turns=four_of_five, pronunciation=None))

    task_area = next(a for a in result.areas if a.id == "task")
    assert task_area.score == 1.2
    assert not task_area.note_kk.startswith("Барлық") and not task_area.note_ru.startswith("Вы выполнили всё")
