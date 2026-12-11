from app.modules.speech.ports import Token
from app.modules.speech.transcript import build_transcript


def test_joins_final_tokens_and_skips_the_fin_marker():
    tokens = [
        Token("Hello", "en", True),
        Token(",", "en", True),
        Token(" I", "en", True),
        Token(" would", "en", True),
        Token("<fin>", None, True),
    ]

    transcript = build_transcript(tokens)

    assert transcript.text == "Hello, I would"


def test_language_shares_count_words_not_tokens():
    tokens = [
        Token(" I", "en", True),
        Token(" want", "en", True),
        Token(" чай", "ru", True),
        Token(" please", "en", True),
    ]

    transcript = build_transcript(tokens)

    assert transcript.languages == {"en": 0.75, "ru": 0.25}
    assert transcript.english_share == 0.75


def test_empty_turn_has_no_languages():
    transcript = build_transcript([Token("<fin>", None, True)])

    assert transcript.text == ""
    assert transcript.languages == {}
    assert transcript.english_share == 0.0


def test_subword_pieces_join_into_one_word():
    tokens = [Token(" choc", "en", True), Token("olate", "en", True), Token(" сүт", "kk", True)]

    transcript = build_transcript(tokens)

    assert transcript.text == "chocolate сүт"
    assert transcript.languages == {"en": 0.5, "kk": 0.5}


def test_timed_tokens_become_words_with_their_least_sure_piece():
    tokens = [
        Token(" choc", "en", True, start_ms=0, end_ms=200, confidence=0.9),
        Token("olate", "en", True, start_ms=200, end_ms=500, confidence=0.6),
        Token(",", "en", True, start_ms=500, end_ms=500, confidence=0.2),
        Token(" сүт", "kk", True, start_ms=800, end_ms=1100, confidence=0.95),
    ]

    words = build_transcript(tokens).words

    assert [(w.text, w.start_ms, w.end_ms, w.language, w.confidence) for w in words] == [
        ("chocolate,", 0, 500, "en", 0.6),  # punctuation never lowers a word's confidence
        ("сүт", 800, 1100, "kk", 0.95),
    ]


def test_tokens_without_timings_give_no_words():
    assert build_transcript([Token(" hello", "en", True)]).words == ()
