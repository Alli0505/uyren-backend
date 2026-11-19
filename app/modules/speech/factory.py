"""Builds the configured speech vendors from settings."""

from collections.abc import Callable

from app.core.config import Settings
from app.modules.speech.dev_tts import MacSayTts, SilentTts
from app.modules.speech.fake import FakeStt
from app.modules.speech.ports import Stt, SttStream, SttUnavailable, Tts
from app.modules.speech.soniox import SonioxStt


class UnconfiguredStt:
    async def open(self, on_partial: Callable[[str], None]) -> SttStream:
        raise SttUnavailable("UYREN_SONIOX_API_KEY is not set")


def build_stt(settings: Settings) -> Stt:
    if settings.speech_provider == "fake":
        return FakeStt(latency_s=settings.fake_stt_ms / 1000)
    if settings.soniox_api_key is None:
        return UnconfiguredStt()
    return SonioxStt(api_key=settings.soniox_api_key.get_secret_value(), url=settings.soniox_url)


def build_tts(settings: Settings) -> Tts:
    if settings.speech_provider == "fake":
        return SilentTts()
    return MacSayTts(settings.tts_voice) if settings.tts_provider == "say" else SilentTts()
