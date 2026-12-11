# ruff: noqa: E501 — word lists and report texts are test data
"""The owner's swear-word list (port of the speaking tool's own tests, 11 Dec 2026)."""

import pytest

from app.modules.assessment.profanity import AUTO, MODEL, check, contains_profanity, mask, rows

CLEAN = """
The class will assess my essay. I pass the glass to my assistant in Scunthorpe.
The peacock sat in the cockpit and drank a cocktail. A shiitake mushroom. Mr Dickens and the bass guitar.
We must assume the therapist is in Essex. Document the analysis. Hello, what a title! He is a classic assassin of grass.
Нельзя употреблять и оскорблять. У корабля и рубля нет сабли. Хлеб, небо, тебя, себя, учебник, мебель, лебедь, гребёт.
Застрахуй машину, он психует, хуже некуда, художник худой, хулиган. Команда ела мандарин, мандат. У барсука сукно.
Мудрый херувим из Херсона пил херес. Фигура фигуриста. Сразу сравнить сражение, страна. Жидкий, жидкость. Поезд, звёзды.
Потребитель требует, колеблется, теребит, погребать. Скипидар. Подстрахуйте его. Дурачиться весело.
Есік ашық, бесік, тесік, кесік. Көтеру керек, көтерме сауда, көтерілді. Боқтау жаман, боқтық сөз айтпа, боқтама.
Адам, жаңам, қаламын. Қатты, қанша, жақсы. Сіз келдіңіз, сіңір. Мен мектепке барамын, ақылды бала.
"""

DIRTY = [
    "What the fuck is this", "you fucking idiot", "f**k off", "fuuuuck", "sh1t happens", "this is bullshit",
    "f.u.c.k you", "stupid b1tch", "oh damn", "he is an asshole", "kiss my ass", "what the hell", "WTF",
    "иди на хуй", "нахуй это", "это пиздец", "ёб твою мать", "заебал уже", "вот блядь", "блять", "ну бля",
    "сука такая", "с.у.к.а", "с*ка", "б***ь", "blyat", "suka blyat", "xyй", "сууука", "ты мудак", "полное говно",
    "мне похер", "ни хрена", "нафиг надо", "чёрт возьми", "ты дебил", "долбоёб", "иди в жопу", "насрать", "охуеть",
    "пиzда", "қотақ", "котакбас", "сіктір", "сиктир", "шешеңді сігейін", "көтіңді қыс", "енеңді ұрайын",
    "ененди урайын", "жәлеп", "қаншық", "сен ақымақсың", "акымак", "боқ жеме", "атаңа нәлет", "итсің",
    "әкеңнің аузын ұрайын", "нақұрыс",
]  # fmt: skip

CONTEXT = [
    "Блин, опять дождь",
    "Dick went home",
    "сенің көтің бар ма, кот",
    "The bloody battle",
    "ол ит сияқты",
]


def test_the_list_is_loaded_with_every_approved_row():
    assert len(rows()) == 147  # README says 146; the file has 147 approved rows


def test_innocent_look_alikes_in_three_languages_raise_no_alarm():
    assert [h for h in check(CLEAN) if h.decide == AUTO] == []


@pytest.mark.parametrize("text", DIRTY)
def test_swear_words_and_their_disguises_are_caught(text):
    assert [h for h in check(text) if h.decide == AUTO], text
    assert contains_profanity(text)


@pytest.mark.parametrize("text", CONTEXT)
def test_words_that_are_ordinary_too_are_never_missed(text):
    """Each holds a word the grader must judge (it may also hold a sure one: «көтің»)."""
    assert any(h.decide == MODEL for h in check(text))


def test_a_hit_points_at_the_word_in_the_original_text():
    text = "Привет, сука, как дела"
    hit = check(text)[0]
    assert text[hit.start : hit.end] == "сука" and hit.severity in ("mild", "obscene", "abuse")


def test_a_masked_word_keeps_its_length_and_first_letter():
    assert mask("fucking") == "f******" and mask("сука,") == "с***,"
