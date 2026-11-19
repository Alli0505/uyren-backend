import time

import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.modules.mission.script import MIN_WORDS, english_words
from app.modules.speech.dev_tts import SilentTts
from app.modules.speech.factory import UnconfiguredStt, build_stt, build_tts
from app.modules.speech.fake import FAKE_ANSWER, FakeStt
from tests.prod_settings import PROD


def make_settings(**overrides) -> Settings:
    return Settings(_env_file=None, env="test", **overrides)


async def test_a_turn_with_audio_returns_the_fixed_english_answer_after_the_latency():
    partials: list[str] = []
    stream = await FakeStt(latency_s=0.05).open(on_partial=partials.append)
    await stream.send(b"\x00" * 3200)
    await stream.send(b"\x00" * 3200)

    started = time.perf_counter()
    heard = await stream.finalize()

    assert time.perf_counter() - started >= 0.045
    assert heard.text == FAKE_ANSWER
    assert heard.languages == {"en": 1.0}
    assert partials == ["I think"]  # one partial per turn, on its first frame


async def test_the_answer_covers_a_point_at_every_level():
    stream = await FakeStt(latency_s=0).open(on_partial=lambda _: None)
    await stream.send(b"\x00" * 10)

    heard = await stream.finalize()

    assert english_words(heard) >= max(MIN_WORDS.values())


async def test_a_turn_without_audio_is_silent_and_each_turn_starts_fresh():
    partials: list[str] = []
    stream = await FakeStt(latency_s=0).open(on_partial=partials.append)
    await stream.send(b"\x00" * 10)
    assert (await stream.finalize()).text == FAKE_ANSWER

    silent = await stream.finalize()

    assert silent.text == "" and silent.languages == {}
    await stream.send(b"\x00" * 10)
    assert partials == ["I think", "I think"]
    await stream.close()


def test_the_fake_provider_builds_the_fake_stt_and_silent_tts():
    settings = make_settings(speech_provider="fake", fake_stt_ms=120, tts_provider="silent")

    stt = build_stt(settings)

    assert isinstance(stt, FakeStt) and stt.latency_s == pytest.approx(0.12)
    assert isinstance(build_tts(settings), SilentTts)


def test_the_fake_provider_ignores_a_soniox_key_and_the_say_voice():
    settings = make_settings(speech_provider="fake", soniox_api_key="k", tts_provider="say")

    assert isinstance(build_stt(settings), FakeStt)
    assert isinstance(build_tts(settings), SilentTts)


def test_the_default_provider_is_unchanged():
    assert isinstance(build_stt(make_settings()), UnconfiguredStt)


def test_prod_refuses_the_fake_speech_provider():
    with pytest.raises(ValidationError, match="UYREN_SPEECH_PROVIDER=fake"):
        Settings(**PROD, speech_provider="fake")


def test_the_fake_latency_must_be_sane():
    with pytest.raises(ValidationError):
        make_settings(fake_stt_ms=-1)
