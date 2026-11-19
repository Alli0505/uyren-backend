"""Scripted Dana: a deterministic stand-in for the Claude reply model, driven by the task's points."""

import asyncio
from collections.abc import AsyncIterator

from app.modules.mission.ports import ReplyChunk, ReplyContext

_ACKS = ("Good.", "Great.", "Thank you.", "Nice.", "Well said.")


class ScriptedDana:
    def __init__(self, chunk_delay_s: float = 0.03) -> None:
        self._delay = chunk_delay_s

    async def stream_reply(self, context: ReplyContext) -> AsyncIterator[ReplyChunk]:
        for chunk in self._plan(context):
            for word in chunk.text.split(" "):
                if word:
                    await asyncio.sleep(self._delay)
                    yield ReplyChunk(word + " ", chunk.speak)

    @staticmethod
    def _plan(context: ReplyContext) -> list[ReplyChunk]:
        upcoming = context.next_point
        if upcoming is None:
            return [ReplyChunk(f"{_ACKS[context.turn % len(_ACKS)]} {context.script.closing}")]
        if context.rescue and not context.script.answer_advances:  # placement moves on regardless
            return [ReplyChunk("Ағылшынша айтып көріңіз: ", speak=False), ReplyChunk(upcoming.ask)]
        if not context.heard.text:
            return [ReplyChunk(f"Sorry, I didn't hear you. {upcoming.ask}")]
        if context.just_covered is None:
            return [ReplyChunk(f"Can you say a little more? {upcoming.ask}")]
        return [ReplyChunk(f"{_ACKS[context.turn % len(_ACKS)]} {upcoming.ask}")]
