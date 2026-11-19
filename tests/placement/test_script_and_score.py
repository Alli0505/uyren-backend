"""The placement call's questions and how its answers set a level (docs/placement-v1.md)."""

from app.modules.placement.score import Answer, placed_level
from app.modules.placement.script import PLACEMENT_REF, PLACEMENT_TASK_ID, placement_script


def answer(point_id, words, english=True, rescue=False):
    return Answer(point_id=point_id, text=" ".join(["word"] * words), english=english, rescue=rescue)


def answers(*word_counts):
    return [answer(f"p{i}", n) for i, n in enumerate(word_counts, start=1)]


def test_the_call_asks_five_questions_from_a1_to_c1():
    script = placement_script()

    assert script.ref == PLACEMENT_REF and script.task_id == PLACEMENT_TASK_ID
    assert [p.id for p in script.points] == ["p1", "p2", "p3", "p4", "p5"]
    assert script.points[0].ask == "Tell me your name and where you are from."
    assert script.answer_advances is True
    assert script.opening.endswith(script.points[0].ask)


def test_passing_every_question_up_to_b1_places_at_b1():
    result = placed_level(answers(5, 8, 12, 9, 2))

    assert result.level == "B1"
    assert [(s.level, s.passed) for s in result.steps] == [
        ("A1", True),
        ("A2", True),
        ("B1", True),
        ("B2", False),
        ("C1", False),
    ]
    assert result.steps[2].words == 12


def test_everything_passed_places_at_c1():
    assert placed_level(answers(3, 6, 10, 15, 20)).level == "C1"


def test_a_failed_a1_places_at_a1():
    assert placed_level(answers(2, 8, 12, 16, 22)).level == "A1"


def test_a_gap_stops_the_climb():
    assert placed_level(answers(5, 2, 12, 16, 22)).level == "A1"


def test_a_rescue_or_non_english_answer_never_passes():
    steps = [
        answer("p1", 5),
        answer("p2", 9, rescue=True),
        answer("p3", 12),
    ]
    assert placed_level(steps).level == "A1"
    assert placed_level([answer("p1", 5), answer("p2", 9, english=False)]).level == "A1"


def test_unanswered_questions_count_as_not_passed():
    result = placed_level([answer("p1", 4)])

    assert result.level == "A1"
    assert [s.words for s in result.steps] == [4, 0, 0, 0, 0]


def test_the_last_answer_to_a_question_counts():
    steps = [answer("p1", 1), answer("p1", 5), answer("p2", 7)]

    assert placed_level(steps).level == "A2"
