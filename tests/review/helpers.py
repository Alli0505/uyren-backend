"""Runs graded with chosen area scores and corrections, mistakes with chosen review dates."""

import uuid
from datetime import timedelta

from app.modules.assessment.models import Mistake
from app.modules.assessment.pipeline import assess_run, queue_assessment
from app.modules.assessment.ports import GradeOutput
from app.modules.assessment.report import Area, Correction
from app.modules.content.sync import sync_speaking
from app.modules.identity.tokens import AccessTokens
from app.modules.mission.runs import TurnRecord, record_finish, record_start, record_turn
from tests.assessment.helpers import GOOD
from tests.content.fixtures import task
from tests.content.test_sync import StubClient

TASKS = ("S-A1-FO-01", "S-A1-FO-02", "S-A1-FO-03")
STRONG = {"task": 2.5, "fluency": 2.5, "language": 2.5}
# Tests still script the four old areas out of 2.5; a six-skill report gets the matching skills out of 10.
SKILLS_OF = {"task": ("cover",), "fluency": ("fluency",), "language": ("grammar", "vocabulary")}


class ScriptedGrader:
    """Gives the area scores (old areas out of 2.5, as six skills out of 10) and number of corrections."""

    name = "scripted"

    def __init__(self, scores: dict[str, float] | None = None, corrections: int = 0) -> None:
        self.scores = {**STRONG, **(scores or {})}
        self.corrections = corrections

    async def grade(self, data) -> GradeOutput:
        areas = [
            Area(id=skill, score=round(v * 4, 1)) for k, v in self.scores.items() for skill in SKILLS_OF[k]
        ]
        fixes = [
            Correction(turn=1, original=f"wrong {i}", better=f"right {i}", why_kk="к", why_ru="р")
            for i in range(self.corrections)
        ]
        return GradeOutput(self.name, areas, fixes, "", "", [])


async def sync_tasks(app) -> None:
    async with app.state.sessionmaker() as session:
        await sync_speaking(
            session,
            StubClient("s1", [task(t, theme="Food & drink", type_ord=i) for i, t in enumerate(TASKS, 1)]),
            now=app.state.clock(),
        )


async def finished_run(app, user_id, task_id=TASKS[0], mission_id=None, turns=GOOD, tick=True):
    """A finished, not yet graded run on `task_id`; by default one minute after the previous one."""
    await sync_tasks(app)
    if tick:
        app.state.clock.advance(minutes=1)  # runs finish in order, as in real use
    now = app.state.clock()
    async with app.state.sessionmaker() as session:
        run_id = await record_start(session, user_id, mission_id, task_id, now=now)
        for i, (text, languages, rescue, covered, ms) in enumerate(turns, start=1):
            record = TurnRecord(i, f"p{i}", text, languages, rescue, covered, ms)
            await record_turn(session, run_id, record, None, now=now)
        await record_finish(session, run_id, len(turns), ["p1", "p2", "p3"], 3, now=now)
        await queue_assessment(session, run_id, now=now)
    return run_id


async def grade(app, run_id, grader=None):
    async with app.state.sessionmaker() as session:
        return await assess_run(
            session, run_id, grader or ScriptedGrader(), None, app.state.audio_store, now=app.state.clock()
        )


async def graded_run(app, user_id, task_id=TASKS[0], grader=None, mission_id=None):
    """A finished run on `task_id`, graded by `grader` (strong scores by default)."""
    run_id = await finished_run(app, user_id, task_id, mission_id)
    await grade(app, run_id, grader)
    return run_id


async def add_mistakes(app, user_id, run_id, due_in_days: list[float]) -> list[uuid.UUID]:
    """One mistake per entry, due that many days from now (negative = already due)."""
    now = app.state.clock()
    rows = [
        Mistake(
            user_id=user_id,
            run_id=run_id,
            turn_index=1,
            original=f"said {i}",
            better=f"better {i}",
            why_kk="к",
            why_ru="р",
            created_at=now - timedelta(days=2),
            next_review_at=now + timedelta(days=days),
        )
        for i, days in enumerate(due_in_days)
    ]
    async with app.state.sessionmaker() as session:
        session.add_all(rows)
        await session.commit()
        return [r.id for r in rows]


def fresh_headers(app, user_id) -> dict[str, str]:
    """A new access token at the test clock's time (they last 15 minutes)."""
    token = AccessTokens(app.state.settings, app.state.clock).issue(user_id)
    return {"Authorization": f"Bearer {token}"}
