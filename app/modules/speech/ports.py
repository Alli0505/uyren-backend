"""Vendor-neutral speech interfaces. Mission code depends only on these, never on a vendor SDK."""

from collections.abc import AsyncIterator, Callable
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


@dataclass(frozen=True)
class ReplyContext:
    mission_id: str
    turn: int
    heard: Transcript
    covered: frozenset[str]
    next_point: str | None
    rescue: bool


@dataclass(frozen=True)
class ReplyChunk:
    """A piece of Dana's reply. `speak=False` pieces (e.g. a Kazakh hint) are shown but not voiced."""

    text: str
    speak: bool = True


class ReplyModel(Protocol):
    def stream_reply(self, context: ReplyContext) -> AsyncIterator[ReplyChunk]: ...


class Tts(Protocol):
    async def synthesize(self, text: str) -> bytes: ...
