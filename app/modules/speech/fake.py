"""A deterministic speech-to-text fake for load tests and local runs.

UYREN_SPEECH_PROVIDER=fake; refused in prod.

Every turn with audio is heard as the same English answer, long enough to cover a point at any level, after a
fixed delay standing in for the vendor's final-transcript latency (docs/hardening-v1.md).
"""

import asyncio
from collections.abc import Callable

from app.modules.speech.ports import SttStream, Transcript

FAKE_ANSWER = "I think this is a good answer because I want to practise my English every day."
FAKE_PARTIAL = "I think"


class FakeSttStream:
    def __init__(self, latency_s: float, on_partial: Callable[[str], None]) -> None:
        self._latency_s = latency_s
        self._on_partial = on_partial
        self._turn_bytes = 0

    async def send(self, pcm: bytes) -> None:
        if self._turn_bytes == 0 and pcm:
            self._on_partial(FAKE_PARTIAL)
        self._turn_bytes += len(pcm)

    async def finalize(self) -> Transcript:
        heard_audio, self._turn_bytes = self._turn_bytes > 0, 0
        await asyncio.sleep(self._latency_s)
        return Transcript(FAKE_ANSWER, {"en": 1.0}) if heard_audio else Transcript("", {})

    async def close(self) -> None:
        self._turn_bytes = 0


class FakeStt:
    def __init__(self, latency_s: float) -> None:
        self.latency_s = latency_s

    async def open(self, on_partial: Callable[[str], None]) -> SttStream:
        return FakeSttStream(self.latency_s, on_partial)


class FakeTranscriber:
    """Hears every sent answer as the same English sentence (load tests, local runs, tests)."""

    def __init__(self, text: str = FAKE_ANSWER) -> None:
        self.text = text
        self.calls: list[str] = []

    async def transcribe(self, wav: bytes, context: str = "") -> Transcript:
        self.calls.append(context)
        return Transcript(self.text, {"en": 1.0}) if self.text else Transcript("", {})
