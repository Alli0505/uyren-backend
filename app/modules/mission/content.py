"""Missions for the voice-turn spike. Week 5 moves this into the curriculum layer over tilmate tasks."""

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Point:
    id: str
    goal_kk: str
    pattern: re.Pattern[str]
    ack: str  # Dana's reaction once the learner has done this point
    ask: str  # Dana's prompt that leads the learner to this point
    model_phrase: str  # what to try saying, used for rescue hints


@dataclass(frozen=True)
class Mission:
    id: str
    title_kk: str
    level: str
    tilmate_task_id: str
    opening: str
    closing: str
    points: tuple[Point, ...]


def _p(regex: str) -> re.Pattern[str]:
    return re.compile(regex, re.IGNORECASE)


_CAFE = Mission(
    id="a1-cafe",
    title_kk="Кафеде",
    level="A1",
    tilmate_task_id="S-A1-PL-01",
    opening="Hello! Welcome to our café. Please say hello and tell me what you would like.",
    closing="Here is your bill. Thank you, and have a nice day!",
    points=(
        Point(
            "greet",
            "Сәлемдес",
            _p(r"\b(hello|hi|hey|good (morning|afternoon|evening))\b"),
            ack="Hello, nice to see you!",
            ask="Please start by saying hello.",
            model_phrase="Hello!",
        ),
        Point(
            "order_self",
            "Өзіңе тапсырыс бер",
            _p(r"\b(i would like|i'd like|i want|i'll have|(can|could) i (have|get)(?! the (bill|check)))\b"),
            ack="Great choice.",
            ask="What would you like to eat and drink?",
            model_phrase="I would like green tea, please.",
        ),
        Point(
            "order_friend",
            "Досыңа тапсырыс бер",
            _p(r"\bfriends?\b"),
            ack="Perfect, that's for your friend.",
            ask="Your friend doesn't eat meat. What would you like for your friend?",
            model_phrase="For my friend, pasta with cheese, please.",
        ),
        Point(
            "bill",
            "Есепшот сұра",
            _p(r"\b(bill|check)\b"),
            ack="Of course.",
            ask="When you are ready, ask me for the bill.",
            model_phrase="Can I have the bill, please?",
        ),
    ),
)

_MISSIONS = {_CAFE.id: _CAFE}


def get_mission(mission_id: str) -> Mission | None:
    return _MISSIONS.get(mission_id)
