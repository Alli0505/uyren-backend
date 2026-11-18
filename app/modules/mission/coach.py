"""Scripted Dana: a deterministic stand-in for the LLM reply until an Anthropic key is configured."""

import asyncio
from collections.abc import AsyncIterator

from app.modules.mission.content import Mission, get_mission
from app.modules.speech.ports import ReplyChunk, ReplyContext


def covered_points(mission: Mission, text: str) -> set[str]:
    return {point.id for point in mission.points if point.pattern.search(text)}


def _next_point(mission: Mission, covered: frozenset[str]):
    return next((p for p in mission.points if p.id not in covered), None)


class ScriptedDana:
    def __init__(self, chunk_delay_s: float = 0.03) -> None:
        self._delay = chunk_delay_s

    async def stream_reply(self, context: ReplyContext) -> AsyncIterator[ReplyChunk]:
        mission = get_mission(context.mission_id)
        if mission is None:
            return
        for chunk in self._plan(mission, context):
            for word in chunk.text.split(" "):
                if word:
                    await asyncio.sleep(self._delay)
                    yield ReplyChunk(word + " ", chunk.speak)

    def _plan(self, mission: Mission, context: ReplyContext) -> list[ReplyChunk]:
        upcoming = _next_point(mission, context.covered)
        if upcoming is None:
            return [ReplyChunk(mission.closing)]
        if context.rescue:
            return [
                ReplyChunk("Ағылшынша айтып көріңіз: ", speak=False),
                ReplyChunk(upcoming.model_phrase),
            ]
        if not context.heard.text:
            return [ReplyChunk(f"Sorry, I didn't hear you. {upcoming.ask}")]
        just_done = [
            p for p in mission.points if p.id in context.covered and p.pattern.search(context.heard.text)
        ]
        ack = just_done[-1].ack if just_done else "Sorry, I didn't catch that."
        return [ReplyChunk(f"{ack} {upcoming.ask}".strip())]
