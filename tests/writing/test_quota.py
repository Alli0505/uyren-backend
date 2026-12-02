import asyncio
from datetime import timedelta

import pytest

from app.modules.answers.service import QuotaUsed
from app.modules.billing.quota import counted_today, slots_used, within_quota
from app.modules.writing.quota import WritingLimit, claim_attempt
from tests.billing.helpers import grant_plus, run_at, seed_tasks
from tests.practice.helpers import learner_at
from tests.writing.helpers import new_attempt, seed_writing


@pytest.fixture
async def learner(app, client, sender):
    async with app.state.sessionmaker() as session:
        await seed_writing(session, app.state.clock())
    await seed_tasks(app)
    user_id, _ = await learner_at(app, client, sender, "A1")
    return user_id


async def _claim(app, user_id, now=None):
    now = now or app.state.clock()
    async with app.state.sessionmaker() as session:
        await claim_attempt(session, new_attempt(user_id), now, free_limit=1, plus_limit=10)


async def _runs(app, user_id, now=None):
    async with app.state.sessionmaker() as session:
        return await counted_today(session, user_id, now or app.state.clock())


async def test_free_learner_writing_uses_the_days_mission(app, learner):
    await _claim(app, learner)
    runs = await _runs(app, learner)
    assert slots_used(runs) == 1
    assert not within_quota(runs, "S-A1-PL-01", 1)  # a spoken mission is now refused


async def test_spoken_mission_blocks_a_free_writing_attempt(app, learner):
    await run_at(app, learner, app.state.clock(), finished=True)
    with pytest.raises(QuotaUsed):
        await _claim(app, learner)


async def test_plus_learner_gets_ten_writing_attempts_a_day(app, learner):
    await grant_plus(app, learner, app.state.clock())
    for _ in range(10):
        await _claim(app, learner)
    with pytest.raises(WritingLimit):
        await _claim(app, learner)


async def test_plus_cap_resets_at_almaty_midnight(app, learner):
    await grant_plus(app, learner, app.state.clock(), days=5)
    for _ in range(10):
        await _claim(app, learner)
    await _claim(app, learner, app.state.clock() + timedelta(days=1))


async def test_two_claims_at_once_count_only_one(app, learner):
    results = await asyncio.gather(_claim(app, learner), _claim(app, learner), return_exceptions=True)
    assert sorted(type(r).__name__ for r in results) == ["NoneType", "QuotaUsed"]
    assert slots_used(await _runs(app, learner)) == 1
