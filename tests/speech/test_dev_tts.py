import shutil
import wave
from io import BytesIO

import pytest

from app.core.config import Settings
from app.modules.speech.dev_tts import MacSayTts, SilentTts, silent_wav
from app.modules.speech.factory import UnconfiguredStt, build_stt, build_tts
from app.modules.speech.ports import SttUnavailable
from app.modules.speech.soniox import SonioxStt


def test_silent_wav_is_a_valid_wave_file():
    with wave.open(BytesIO(silent_wav(0.5)), "rb") as w:
        assert w.getnchannels() == 1 and w.getsampwidth() == 2
        assert w.getnframes() == 11025


async def test_silent_tts_returns_wav():
    assert (await SilentTts().synthesize("hi")).startswith(b"RIFF")


@pytest.mark.skipif(shutil.which("say") is None, reason="macOS only")
async def test_mac_say_produces_speech():
    audio = await MacSayTts().synthesize("Hello there")

    with wave.open(BytesIO(audio), "rb") as w:
        assert w.getnframes() > 5000


def test_factory_picks_vendors_from_settings():
    plain = Settings(_env_file=None, env="test")
    keyed = Settings(_env_file=None, env="test", soniox_api_key="k")

    assert isinstance(build_stt(plain), UnconfiguredStt)
    assert isinstance(build_stt(keyed), SonioxStt)
    assert isinstance(build_tts(plain), SilentTts)


async def test_unconfigured_stt_explains_itself():
    with pytest.raises(SttUnavailable, match="SONIOX"):
        await UnconfiguredStt().open(on_partial=lambda _: None)
