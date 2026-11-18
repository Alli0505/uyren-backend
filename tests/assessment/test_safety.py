import pytest

from app.modules.assessment.safety import contains_profanity


@pytest.mark.parametrize(
    "text",
    [
        "what the fuck",
        "This is SHIT",
        "ты сука",
        "блять опять",
        "Fuck!",
        "иди нахуй",
        "да похуй",
        "охуенно",
        "заебал уже",
        "выебал",
        "ебу я",
        "жопа",
        "говно",
        "пидор",
        "залупа",
        "гондон",
        "dickhead",
        "bastard",
        "сігейін",
        "сіктір",
        "қотақ",
    ],
)
def test_profanity_in_any_language_is_caught(text):
    assert contains_profanity(text)


@pytest.mark.parametrize(
    "text",
    [
        "I'd like a scone",
        "Scunthorpe is a town",
        "assessment",
        "hello",
        "",
        "сукно и шапка",
        "застрахуйте машину",
        "небо голубое",
        "себе и тебе",
        "хлеб",
        "есік ашық",
        "жоспар бойынша",
        "Moby Dick is a book",
        "Dickens wrote it",
        "сікірді",
    ],
)
def test_ordinary_words_are_not_flagged(text):
    assert not contains_profanity(text)
