import json

from app.modules.content.writing_sync import FIXTURE
from app.modules.writing.checks import copy_share, precheck, word_count
from app.modules.writing.models import COPIED, NOT_ENGLISH, TOO_SHORT, UNSAFE
from tests.writing.helpers import task_row

DATA = json.loads(FIXTURE.read_text(encoding="utf-8"))
TASK = next(t for t in DATA["tasks"] if t["id"] == "W-A1-01")
MODEL = next(m for m in DATA["models"] if m["id"] == "W-A1-01")["model_answer"]
OWN = (
    "Hello Dias,\nI am so sorry! I missed the first bus because my little brother could not find his shoes. "
    "I will arrive at half past five, so please buy the tickets and keep a seat for me.\nAsel"
)


def _check(text: str, task: dict | None = None) -> str | None:
    return precheck(text, task or TASK, MODEL, 0.30)


def test_word_count_follows_tilmates_rule():
    assert word_count("I'm late, sorry — see you at 5:30! well-known") == 9
    assert word_count("") == 0


def test_too_short_below_thirty_percent_of_min():
    assert _check("Hi Dias sorry I am late") == TOO_SHORT  # 6 words, min 25 → 7.5
    assert _check("Hi Dias sorry I am late today") == TOO_SHORT  # 7
    assert _check("Hi Dias sorry I am late today friend") is None  # 8


def test_own_text_passes():
    assert _check(OWN) is None


def test_mostly_cyrillic_is_not_english():
    text = (
        "Привет Диас, извини, я опаздываю в кино, мой автобус очень медленный, буду в пять пятнадцать. Asel"
    )
    assert _check(text) == NOT_ENGLISH


def test_kazakh_in_latin_is_not_english():
    text = (
        "Salem Dias, men kinoga keshigip jatyrmyn, avtobus ote baiau jurip jatyr, "
        "men bes jarymda kelemin. Asel"
    )
    assert _check(text) == NOT_ENGLISH


def test_copying_the_model_answer_is_caught():
    copied = MODEL.replace("Dias", "Arman").replace("Aruzhan", "Dana").replace("quarter past five", "six")
    assert _check(copied) == COPIED
    assert copy_share(copied, MODEL, TASK["phrases"]) >= 0.30


def test_using_the_task_phrases_is_not_copying():
    text = (
        "Hi Dias,\nSorry, I'm late. My bus is stuck near the bridge and nobody knows why. "
        "I can be there at six, I think. Start the film without me if you want.\nMarat"
    )
    assert copy_share(text, MODEL, TASK["phrases"]) < 0.30
    assert _check(text) is None


def test_short_texts_have_no_copy_share():
    assert copy_share("Hi there", MODEL, []) == 0.0


def test_profanity_is_unsafe():
    text = (
        "Hi Dias, sorry, the fucking bus is late again and I will come at six, "
        "keep a seat for me please. Asel"
    )
    assert _check(text, task_row()) == UNSAFE


def test_every_fixture_model_answer_reads_as_english():
    for task, model in zip(DATA["tasks"], DATA["models"], strict=True):
        assert precheck(model["model_answer"], task, None, 0.30) is None, task["id"]
