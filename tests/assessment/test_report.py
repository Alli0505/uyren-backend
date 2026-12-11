"""Six-skill report rules (owner's speaking tool, 11 Dec 2026)."""

import pytest

from app.modules.assessment.report import Area, band_for, total_for
from app.modules.assessment.six_skills import (
    DEDUCT,
    SKILLS,
    Candidate,
    Heard,
    counted_swears,
    deduction,
    facts,
    fix_labels,
    heard_words,
    masked_text,
    non_english_spans,
    split_boxes,
    swear_candidates,
)


def skills(*scores):
    """Six skills in chart order, out of 10 (None = not measured)."""
    return [Area(id=k, score=s, not_scored=s is None) for k, s in zip(SKILLS, scores, strict=True)]


def test_total_is_the_average_of_the_scored_skills():
    assert total_for(skills(8.4, 8.0, 8.8, 6.8, 7.1, 8.6)) == 8.0
    assert total_for(skills(None, None, 10.0, 8.0, None, 9.0)) == 9.0
    assert total_for(skills(None, None, None, None, None, None)) is None


@pytest.mark.parametrize(
    ("total", "band"),
    [
        (10.0, "above"),
        (9.0, "above"),
        (8.9, "at"),
        (7.5, "at"),
        (6.0, "almost"),
        (5.9, "below"),
        (0, "below"),
    ],
)
def test_bands_are_the_tools_words_excellent_strong_good_keep_going(total, band):
    assert band_for(total) == band


def test_three_lowest_go_to_improve_three_highest_are_nicely_done():
    done, improve = split_boxes(skills(8.4, 8.0, 8.8, 6.8, 7.1, 8.6))
    assert done == ["cover", "vocabulary", "pronunciation"]
    assert improve == ["fluency", "grammar", "intonation"]


def test_excellent_is_always_nicely_done_and_keep_going_always_to_improve():
    done, improve = split_boxes(skills(9.5, 9.2, 9.6, 9.1, 7.8, 8.2))
    assert set(improve) == {"grammar", "vocabulary"} and len(done) == 4
    assert split_boxes(skills(*[9.5] * 6))[1] == []
    assert split_boxes(skills(*[4.0] * 6))[0] == []


def test_ties_go_to_improve_in_the_owners_order():
    assert split_boxes(skills(*[8.0] * 6))[1] == ["grammar", "vocabulary", "fluency"]


def test_unmeasured_skills_sit_in_no_box():
    done, improve = split_boxes(skills(None, None, 9.0, 7.0, 6.5, 8.0))
    assert "pronunciation" not in done + improve and "intonation" not in done + improve


def _words(text, langs=None, times=None, confs=None):
    found = heard_words(1, text, None, "en")
    return [
        Heard(
            1,
            w.text,
            (langs or {}).get(i, "en"),
            (confs or {}).get(i, 1.0),
            w.char_start,
            w.char_end,
            *((times or {}).get(i, (None, None))),
        )
        for i, w in enumerate(found)
    ]


def test_a_sure_swear_word_costs_points_and_a_doubtful_hearing_does_not():
    text = "the delivery was so fucking slow"
    words = _words(text)
    found = swear_candidates(words, {1: text})
    assert [(c.index, c.severity, c.decide) for c in found] == [(4, "obscene", "auto")]
    assert counted_swears(words, found, {}) == [(4, "obscene")]
    assert deduction(counted_swears(words, found, {})) == DEDUCT["obscene"] == 0.5

    unsure = _words(text, confs={4: 0.6})
    assert counted_swears(unsure, found, {}) == []  # high confidence only (the tool used 0.50)


def test_the_grader_decides_ordinary_words_and_may_add_insults():
    text = "Блин I am late and he is a dog"
    words = _words(text)
    found = swear_candidates(words, {1: text})
    assert [c.decide for c in found] == ["model"]
    assert counted_swears(words, found, {}) == []  # a context word without a verdict never counts
    verdicts = {0: {"is_swear": False, "severity": "mild"}, 8: {"is_swear": True, "severity": "abuse"}}
    assert counted_swears(words, found, verdicts) == [(8, "abuse")]


def test_masking_keeps_every_position():
    text = "so fucking slow"
    words = _words(text)
    assert masked_text(text, words, [1]) == "so f****** slow"


def test_labels_are_fixed_latin_is_english_russian_rows_are_russian_grader_last():
    words = _words("hello сука мен", langs={0: "kk", 1: "kk", 2: "ru"})
    fixed = fix_labels(words, [Candidate(1, "obscene", "auto", "RU-010")], {2: "kk"})
    assert [w.lang for w in fixed] == ["en", "ru", "kk"]


def test_words_a_minute_count_english_speaking_time_only():
    times = {0: (0, 400), 1: (500, 900), 2: (1000, 3000), 3: (3100, 3500), 4: (6000, 6400)}
    words = _words("I want сүт please now", langs={2: "kk"}, times=times)

    f = facts(words, {1: 7000})

    assert non_english_spans(words, 1) == ((1000, 3000),)
    assert f.seconds == 6.4 and f.english_words == 4 and f.english_share == 80
    assert f.wpm == round(4 / 4.4 * 60)  # 6.4 s spoken, 2 s of it Kazakh
    assert [(p.after_word, p.seconds) for p in f.long_pauses] == [(3, 2.5)]


def test_live_turns_without_timings_use_the_recorded_length():
    words = _words("Hello nice to meet you")
    assert facts(words, {1: 3000}).wpm == 100


def test_a_spelled_out_swear_covers_every_letter_word():
    from app.modules.assessment.six_skills import swear_lines

    text = "go f u c k yourself"
    words = _words(text)
    found = swear_candidates(words, {1: text})
    assert [(c.index, c.last) for c in found] == [(1, 4)]
    [line] = swear_lines(words, counted_swears(words, found, {}), {1: text}, found)
    assert text[line.start : line.end] == "f u c k"


def test_a_dotted_capital_i_never_shifts_a_position():
    from app.modules.assessment.profanity import check

    text = "İ fuck it"
    [hit] = check(text)
    assert text[hit.start : hit.end] == "fuck"
