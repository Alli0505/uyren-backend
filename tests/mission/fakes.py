"""Fakes for driving a MissionSession without a network."""

import asyncio
import json
from dataclasses import dataclass, field

from app.modules.speech.ports import SttUnavailable, Transcript


@dataclass
class FakeTransport:
    inbox: asyncio.Queue = field(default_factory=asyncio.Queue)
    sent: list = field(default_factory=list)
    closed_with: int | None = None

    async def receive(self):
        await asyncio.sleep(0)  # a real socket suspends between messages; let other tasks run
        return await self.inbox.get()

    async def send_text(self, text: str) -> None:
        self.sent.append(json.loads(text))

    async def send_bytes(self, data: bytes) -> None:
        self.sent.append(data)

    async def close(self, code: int) -> None:
        self.closed_with = code

    def put(self, message) -> None:
        self.inbox.put_nowait(json.dumps(message) if isinstance(message, dict) else message)

    def of_type(self, kind: str) -> list[dict]:
        return [m for m in self.sent if isinstance(m, dict) and m.get("type") == kind]


@dataclass
class FakeStream:
    script: list
    received: bytearray = field(default_factory=bytearray)
    on_partial: object = None
    closed: bool = False

    async def send(self, pcm: bytes) -> None:
        self.received.extend(pcm)
        if self.on_partial:
            self.on_partial("partial words")

    async def finalize(self) -> Transcript:
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    async def close(self) -> None:
        self.closed = True


@dataclass
class FakeStt:
    script: list
    opened: int = 0
    stream: FakeStream | None = None

    async def open(self, on_partial):
        self.opened += 1
        if self.script and isinstance(self.script[0], SttUnavailable) and self.script[0].args == ("open",):
            raise self.script.pop(0)
        self.stream = FakeStream(self.script, on_partial=on_partial)
        return self.stream


class FakeTts:
    async def synthesize(self, text: str) -> bytes:
        return b"RIFF" + text.encode()[:8]


def en(text: str) -> Transcript:
    return Transcript(text=text, languages={"en": 1.0} if text else {})


class FakeCatalog:
    def __init__(self, scripts):
        self.scripts = scripts

    async def get(self, ref):
        return self.scripts.get(ref)


@dataclass
class FakeRecorder:
    started: list = field(default_factory=list)
    finished: list = field(default_factory=list)
    turns: list = field(default_factory=list)
    run_id: object = field(default_factory=lambda: __import__("uuid").uuid4())

    async def turn(self, run_id, record, audio):
        self.turns.append((record, audio))

    async def start(self, user_id, script):
        self.started.append((user_id, script.task_id))
        return self.run_id

    async def finish(self, run_id, turns, covered, total):
        self.finished.append((turns, covered, total))
