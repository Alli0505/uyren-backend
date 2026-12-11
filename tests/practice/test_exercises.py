"""Exercise view and server-side marking (docs/practice-v1.md)."""

from app.modules.practice.exercises import exercise_view, is_correct, normalise
from tests.practice.fixtures import EN_TO_RU, FIND_MISTAKE, GAP_CHOICE, NOT_KK_READY, TYPE_FORM


def test_view_has_ru_and_kk_variants_when_kk_ready():
    view = exercise_view(EN_TO_RU["id"], EN_TO_RU)

    assert view["id"] == EN_TO_RU["id"] and view["format"] == "en_to_ru" and view["mode"] == "choice"
    assert view["ru"]["prompt"] == EN_TO_RU["prompt"]
    assert [o["text"] for o in view["kk"]["options"]][0].startswith("Көп тілге")
    assert view["kk"]["options"][0]["correct"] is True
    assert view["ru"]["options"][1]["explanation"] == "Время не то"
    assert view["kk"]["title"] == "Бос орынға сөз таңдаңыз"


def test_view_kk_is_none_when_not_kk_ready():
    assert exercise_view(NOT_KK_READY["id"], NOT_KK_READY)["kk"] is None


def test_tap_and_type_views_carry_their_mode():
    tap = exercise_view(FIND_MISTAKE["id"], FIND_MISTAKE)
    typed = exercise_view(TYPE_FORM["id"], TYPE_FORM)

    assert tap["mode"] == "tap" and tap["tap"] == {"index": 0, "start": 0, "end": 9}
    assert tap["kk"]["explanation"].startswith("Қате")
    assert tap["correct_sentence"].startswith("Translated")
    assert typed["mode"] == "type" and typed["ru"]["instruction"].startswith("Дети")
    assert typed["ru"]["accepted"] == ["I'm going", "I am going"]


def test_choice_answer_marked_by_option_text():
    assert is_correct(GAP_CHOICE, "ru", "baked") is True
    assert is_correct(GAP_CHOICE, "ru", "baking") is False
    assert is_correct(EN_TO_RU, "kk", "Көп тілге аударылған кітап барлық жерде танымал.") is True
    assert is_correct(EN_TO_RU, "kk", "Переведённая на многие языки, книга популярна везде.") is False


def test_typed_answer_accepts_answer_and_accepted_after_normalising():
    assert is_correct(TYPE_FORM, "ru", "  i’M   going ") is True
    assert is_correct(TYPE_FORM, "kk", "I am going") is True
    assert is_correct(TYPE_FORM, "ru", "I going") is False


def test_tap_answer_ignores_case_and_punctuation():
    assert is_correct(FIND_MISTAKE, "ru", "translate,") is True
    assert is_correct(FIND_MISTAKE, "kk", "book") is False


def test_kk_answer_on_item_without_kk_is_marked_against_ru():
    answer = "Переведённая на многие языки, книга популярна везде."
    assert is_correct(NOT_KK_READY, "kk", answer) is True


def test_unknown_answer_is_wrong():
    assert is_correct(GAP_CHOICE, "ru", "") is False
    assert is_correct(GAP_CHOICE, "ru", "something else") is False


def test_normalise():
    assert normalise("  I’M   Going ") == "i'm going"


def _right_index(view: dict, lang: str = "ru") -> int:
    return next(n for n, o in enumerate(view[lang]["options"]) if o["correct"])


def test_options_are_shuffled_so_the_right_one_is_not_always_first():
    # tilmate lists the right option first in every item.
    views = [exercise_view(GAP_CHOICE["id"], GAP_CHOICE, seed=f"set-{n}") for n in range(40)]
    positions = {_right_index(view) for view in views}

    assert positions == {0, 1, 2}


def test_the_same_seed_gives_the_same_order_in_every_language():
    one = exercise_view(GAP_CHOICE["id"], GAP_CHOICE, seed="set-7")
    two = exercise_view(GAP_CHOICE["id"], GAP_CHOICE, seed="set-7")

    assert one == two
    assert [o["text"] for o in one["ru"]["options"]] == [o["text"] for o in one["kk"]["options"]]
    assert [o["text"] for o in one["en"]["options"]] == [o["text"] for o in one["ru"]["options"]]


def test_a_judge_item_always_shows_correct_then_incorrect():
    judge = {
        **GAP_CHOICE,
        "format": "judge",
        "options": [
            {"text": "incorrect", "is_correct": True},
            {"text": "correct", "is_correct": False},
        ],
        "options_kk": [],
    }
    for n in range(10):
        texts = [o["text"] for o in exercise_view("j", judge, seed=f"s{n}")["ru"]["options"]]
        assert texts == ["correct", "incorrect"]
