"""What a mission needs from Dana's reply model. The Claude adapter will implement the same interface."""

from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Protocol

from app.modules.mission.script import MissionScript
from app.modules.speech.ports import Transcript


@dataclass(frozen=True)
class ReplyChunk:
    """A piece of Dana's reply. `speak=False` pieces (e.g. a Kazakh hint) are shown but not voiced."""

    text: str
    speak: bool = True


@dataclass(frozen=True)
class ReplyContext:
    script: MissionScript
    turn: int
    heard: Transcript
    covered: frozenset[str]
    just_covered: str | None
    rescue: bool

    @property
    def next_point(self):
        return next((p for p in self.script.points if p.id not in self.covered), None)


class ReplyModel(Protocol):
    def stream_reply(self, context: ReplyContext) -> AsyncIterator[ReplyChunk]: ...
