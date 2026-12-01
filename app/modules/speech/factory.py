"""Builds the configured speech vendors from settings."""

from collections.abc import Callable

import httpx

from app.core.config import Settings
from app.modules.assessment.ports import PronunciationScorer
from app.modules.speech.azure_pronunciation import AzurePronunciation
from app.modules.speech.dev_tts import MacSayTts, SilentTts
from app.modules.speech.fake import FakeStt, FakeTranscriber
from app.modules.speech.ports import (
    Stt,
    SttStream,
    SttUnavailable,
    Transcriber,
    Transcript,
    TranscriptionFailed,
    Tts,
)
from app.modules.speech.soniox import SonioxStt
from app.modules.speech.soniox_async import SonioxTranscriber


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


class UnconfiguredTranscriber:
    async def transcribe(self, wav: bytes, context: str = "") -> Transcript:
        raise TranscriptionFailed("UYREN_SONIOX_API_KEY is not set")


def build_transcriber(settings: Settings, http: httpx.AsyncClient) -> Transcriber:
    if settings.speech_provider == "fake":
        return FakeTranscriber()
    if settings.soniox_api_key is None:
        return UnconfiguredTranscriber()
    return SonioxTranscriber(http, settings.soniox_api_key.get_secret_value(), settings.soniox_async_url)


def build_scorer(settings: Settings, http: httpx.AsyncClient) -> PronunciationScorer | None:
    if (
        settings.speech_provider == "fake"
        or settings.azure_speech_key is None
        or not settings.azure_speech_region
    ):
        return None
    return AzurePronunciation(
        http, settings.azure_speech_key.get_secret_value(), settings.azure_speech_region
    )
