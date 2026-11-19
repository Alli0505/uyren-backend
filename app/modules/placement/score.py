"""Turns the placement answers into a level: climb from A1 while each question passes."""

import re
from dataclasses import dataclass

from app.modules.placement.script import QUESTIONS

_WORD = re.compile(r"[A-Za-z']+")


@dataclass(frozen=True)
class Answer:
    point_id: str | None
    text: str
    english: bool  # mostly English, as the speech service tagged it
    rescue: bool


@dataclass(frozen=True)
class Step:
    level: str
    point_id: str
    words: int
    passed: bool


@dataclass(frozen=True)
class Placement:
    level: str
    steps: tuple[Step, ...]
    provisional: bool = True  # word counts only, until the Claude grader judges the answers


def _words(answer: Answer | None) -> int:
    if answer is None or answer.rescue or not answer.english:
        return 0
    return len(_WORD.findall(answer.text))


def placed_level(answers: list[Answer]) -> Placement:
    last = {a.point_id: a for a in answers}  # a question asked again: the latest answer counts
    steps = tuple(
        Step(level, pid, words, words >= needed)
        for pid, level, _, needed in QUESTIONS
        for words in (_words(last.get(pid)),)
    )
    level = QUESTIONS[0][1]
    for step in steps:
        if not step.passed:
            break
        level = step.level
    return Placement(level=level, steps=steps)
