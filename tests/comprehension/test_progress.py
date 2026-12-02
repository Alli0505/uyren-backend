"""Listening and reading keep the streak and show in Прогресс (docs/listening-reading-v1.md)."""

from datetime import timedelta

from app.modules.comprehension.models import ComprehensionRun
from tests.billing.helpers import run_at, seed_tasks
from tests.practice.helpers import learner_at


async def _run(app, user_id, days_ago=0, source="reading", item_id="R-A1-01", correct=1, total=2):
    async with app.state.sessionmaker() as session:
        session.add(
            ComprehensionRun(
                user_id=user_id,
                source=source,
                item_id=item_id,
                answers={},
                correct=correct,
                total=total,
                item_hash="h",
                finished_at=app.state.clock() - timedelta(days=days_ago),
            )
        )
        await session.commit()


async def _progress(client, headers):
    return (await client.get("/v1/progress?level=A2", headers=headers)).json()["data"]


async def test_a_reading_day_keeps_the_streak(app, client, sender):
    user_id, headers = await learner_at(app, client, sender)
    await seed_tasks(app)
    await run_at(app, user_id, app.state.clock() - timedelta(days=2), finished=True)
    await _run(app, user_id, days_ago=1)
    await _run(app, user_id, days_ago=0, source="listening", item_id="L-A1-01")
    assert (await _progress(client, headers))["streak"] == {"days": 3, "today_done": True, "best": 3}


async def test_week_and_totals_count_comprehension(app, client, sender):
    user_id, headers = await learner_at(app, client, sender)
    await _run(app, user_id, days_ago=0)
    await _run(app, user_id, days_ago=0, item_id="R-A1-02")
    data = await _progress(client, headers)
    assert data["week"][-1]["missions"] == 2 and data["totals"]["missions"] == 2


async def test_skill_done_counts_distinct_items(app, client, sender):
    user_id, headers = await learner_at(app, client, sender)
    await _run(app, user_id, item_id="R-A1-01")
    await _run(app, user_id, item_id="R-A1-01")
    await _run(app, user_id, item_id="R-A1-02")
    await _run(app, user_id, source="listening", item_id="L-A1-01")
    skills = (await _progress(client, headers))["skills"]
    assert skills["reading"]["done"] == 2 and skills["listening"]["done"] == 1


async def test_recent_score_over_last_five_runs_with_repeats(app, client, sender):
    user_id, headers = await learner_at(app, client, sender)
    await _run(app, user_id, days_ago=10, correct=0, total=10)  # older than the last five: not counted
    for days_ago in (5, 4, 3, 2, 1):
        await _run(app, user_id, days_ago=days_ago, item_id="R-A1-01", correct=4, total=5)
    assert (await _progress(client, headers))["skills"]["reading"]["recent_score"] == 0.8


async def test_skill_empty_is_zero_and_null(app, client, sender):
    _, headers = await learner_at(app, client, sender)
    skills = (await _progress(client, headers))["skills"]
    assert skills["listening"] == {"done": 0, "recent_score": None}
    assert skills["reading"] == {"done": 0, "recent_score": None}
