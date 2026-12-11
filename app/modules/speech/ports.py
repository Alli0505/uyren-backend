"""Vendor-neutral speech interfaces. Mission code depends only on these, never on a vendor SDK."""

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Protocol


@dataclass(frozen=True)
class Token:
    text: str
    language: str | None
    is_final: bool
    start_ms: int | None = None
    end_ms: int | None = None
    confidence: float | None = None


@dataclass(frozen=True)
class Word:
    """One heard word: where it is in the recording, its language, and how sure the service was."""

    text: str
    start_ms: int
    end_ms: int
    language: str
    confidence: float = 1.0

    def as_json(self) -> dict:
        return {
            "text": self.text,
            "start": self.start_ms,
            "end": self.end_ms,
            "lang": self.language,
            "conf": round(self.confidence, 3),
        }


@dataclass(frozen=True)
class Transcript:
    text: str
    languages: dict[str, float] = field(default_factory=dict)
    # Filled by the file transcriber (sent answers); live turns have no timings.
    words: tuple[Word, ...] = ()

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
