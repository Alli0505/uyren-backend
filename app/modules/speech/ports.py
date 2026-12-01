"""Vendor-neutral speech interfaces. Mission code depends only on these, never on a vendor SDK."""

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Protocol


@dataclass(frozen=True)
class Token:
    text: str
    language: str | None
    is_final: bool


@dataclass(frozen=True)
class Transcript:
    text: str
    languages: dict[str, float] = field(default_factory=dict)

    @property
    def english_share(self) -> float:
        return self.languages.get("en", 0.0)


class SttUnavailable(Exception):
    """The speech-to-text service failed; the current turn can be retried."""


class SttStream(Protocol):
    async def send(self, pcm: bytes) -> None: ...
    async def finalize(self) -> Transcript: ...
    async def close(self) -> None: ...


class Stt(Protocol):
    async def open(self, on_partial: Callable[[str], None]) -> SttStream: ...


class Tts(Protocol):
    async def synthesize(self, text: str) -> bytes: ...


class TranscriptionFailed(Exception):
    """A recorded answer could not be transcribed now; the grading job is retried."""


class Transcriber(Protocol):
    """Whole-recording speech-to-text for sent answers (docs/answers-v1.md). `context` is the task's own
    wording, which helps the vendor spell names and place words."""

    async def transcribe(self, wav: bytes, context: str = "") -> Transcript: ...
