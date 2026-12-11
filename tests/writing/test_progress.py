"""Writing keeps the streak and shows in Прогресс (docs/writing-v1.md)."""

import pytest

from app.modules.writing.models import OFF_TOPIC
from tests.practice.helpers import learner_at
from tests.writing.helpers import graded_attempt, seed_writing


@pytest.fixture
async def learner(app, client):
    async with app.state.sessionmaker() as session:
        await seed_writing(session, app.state.clock())
    return await learner_at(app, client, "A1")


async def _progress(client, headers):
    return (await client.get("/v1/progress?level=A1", headers=headers)).json()["data"]


async def test_writing_skill_before_any_text(client, learner):
    _, headers = learner
    assert (await _progress(client, headers))["skills"]["writing"] == {
        "done": 0,
        "recent_total": None,
        "max_total": 10.0,
    }


async def test_writing_skill_done_and_recent_total(app, client, learner):
    user_id, headers = learner
    await graded_attempt(app, user_id, "W-A1-01", 3.9, days_ago=2)
    await graded_attempt(app, user_id, "W-A1-01", 4.41, days_ago=1)
    await graded_attempt(app, user_id, "W-A1-02", 4.6)
    await graded_attempt(app, user_id, "W-A1-03", None, status=OFF_TOPIC, band=None)
    skill = (await _progress(client, headers))["skills"]["writing"]
    assert skill == {"done": 2, "recent_total": 4.3, "max_total": 10.0}  # learners see writing out of 10


async def test_graded_writing_keeps_the_streak(app, client, learner):
    user_id, headers = learner
    await graded_attempt(app, user_id, days_ago=1)
    await graded_attempt(app, user_id, "W-A1-02", days_ago=0)
    data = await _progress(client, headers)
    assert data["streak"] == {"days": 2, "today_done": True, "best": 2}
    assert data["week"][-1]["missions"] == 1 and data["totals"]["missions"] == 2


async def test_an_ungraded_text_is_not_a_learning_day(app, client, learner):
    user_id, headers = learner
    await graded_attempt(app, user_id, total=None, status=OFF_TOPIC, band=None)
    assert (await _progress(client, headers))["streak"]["today_done"] is False
