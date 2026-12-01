"""Soniox async adapter against a mocked HTTP API (docs.soniox.com, checked 2026-11-30)."""

import json

import httpx
import pytest

from app.modules.speech.ports import TranscriptionFailed
from app.modules.speech.soniox_async import SonioxTranscriber

TOKENS = [
    {"text": "Hel", "start_ms": 0, "end_ms": 100, "language": "en"},
    {"text": "lo", "start_ms": 100, "end_ms": 200, "language": "en"},
    {"text": " сәлем", "start_ms": 300, "end_ms": 600, "language": "kk"},
    {"text": " friend", "start_ms": 700, "end_ms": 900, "language": "en"},
]


class FakeSoniox:
    def __init__(self, statuses=("processing", "completed"), fail_on=None):
        self.statuses = list(statuses)
        self.fail_on = fail_on
        self.calls: list[tuple[str, str]] = []
        self.created: dict = {}

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        self.calls.append((request.method, path))
        assert request.headers["Authorization"] == "Bearer k"
        if self.fail_on == (request.method, path):
            return httpx.Response(500)
        if (request.method, path) == ("POST", "/v1/files"):
            assert b'name="file"' in request.content
            return httpx.Response(201, json={"id": "f1"})
        if (request.method, path) == ("POST", "/v1/transcriptions"):
            self.created = json.loads(request.content)
            return httpx.Response(201, json={"id": "t1", "status": "queued"})
        if (request.method, path) == ("GET", "/v1/transcriptions/t1"):
            status = self.statuses.pop(0)
            return httpx.Response(
                200, json={"id": "t1", "status": status, "error_type": "x", "error_message": "y"}
            )
        if (request.method, path) == ("GET", "/v1/transcriptions/t1/transcript"):
            return httpx.Response(200, json={"id": "t1", "text": "Hello сәлем friend", "tokens": TOKENS})
        if request.method == "DELETE":
            return httpx.Response(204)
        return httpx.Response(404)


def _transcriber(api: FakeSoniox) -> SonioxTranscriber:
    http = httpx.AsyncClient(transport=httpx.MockTransport(api))
    return SonioxTranscriber(http, "k", poll_s=0, timeout_s=5)


async def test_transcribes_with_language_per_word_then_deletes_everything():
    api = FakeSoniox()

    heard = await _transcriber(api).transcribe(b"RIFF", context="At the café")

    assert heard.text == "Hello сәлем friend"
    assert heard.languages == {"en": 0.67, "kk": 0.33}
    assert api.created == {
        "model": "stt-async-v6",
        "file_id": "f1",
        "language_hints": ["en", "kk", "ru"],
        "enable_language_identification": True,
        "context": "At the café",
    }
    assert api.calls[-2:] == [("DELETE", "/v1/transcriptions/t1"), ("DELETE", "/v1/files/f1")]


async def test_vendor_error_fails_and_still_cleans_up():
    api = FakeSoniox(statuses=("error",))

    with pytest.raises(TranscriptionFailed, match="x: y"):
        await _transcriber(api).transcribe(b"RIFF")

    assert ("DELETE", "/v1/files/f1") in api.calls


async def test_http_failure_is_a_transcription_failure_and_a_failed_delete_is_not():
    with pytest.raises(TranscriptionFailed):
        await _transcriber(FakeSoniox(fail_on=("POST", "/v1/transcriptions"))).transcribe(b"RIFF")

    heard = await _transcriber(FakeSoniox(fail_on=("DELETE", "/v1/files/f1"))).transcribe(b"RIFF")
    assert heard.text == "Hello сәлем friend"


async def test_gives_up_when_the_transcript_takes_too_long():
    api = FakeSoniox(statuses=["processing"] * 1000)
    transcriber = SonioxTranscriber(
        httpx.AsyncClient(transport=httpx.MockTransport(api)), "k", poll_s=0, timeout_s=0
    )

    with pytest.raises(TranscriptionFailed, match="in time"):
        await transcriber.transcribe(b"RIFF")


async def test_factory_picks_vendors_from_settings():
    from app.core.config import Settings
    from app.modules.speech.azure_pronunciation import AzurePronunciation
    from app.modules.speech.factory import UnconfiguredTranscriber, build_scorer, build_transcriber
    from app.modules.speech.fake import FakeTranscriber

    http = httpx.AsyncClient()
    bare = Settings(_env_file=None, env="test", soniox_api_key="", azure_speech_key="k")
    keyed = Settings(
        _env_file=None, env="test", soniox_api_key="s", azure_speech_key="k", azure_speech_region="x"
    )

    assert isinstance(build_transcriber(bare, http), UnconfiguredTranscriber)
    with pytest.raises(TranscriptionFailed, match="UYREN_SONIOX_API_KEY"):
        await build_transcriber(bare, http).transcribe(b"")
    assert isinstance(build_transcriber(keyed, http), SonioxTranscriber)
    assert isinstance(
        build_transcriber(keyed.model_copy(update={"speech_provider": "fake"}), http), FakeTranscriber
    )
    assert build_scorer(bare, http) is None  # no region
    assert isinstance(build_scorer(keyed, http), AzurePronunciation)
