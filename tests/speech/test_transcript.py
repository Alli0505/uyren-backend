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
