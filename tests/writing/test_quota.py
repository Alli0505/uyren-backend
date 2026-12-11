"""Sending a text: the set gate decides (docs/daily-sets-v1.md); there is no daily count of texts."""

import asyncio

import pytest

from app.modules.answers.service import QuotaUsed
from app.modules.placement.models import CHOSEN
from app.modules.placement.service import set_level
from app.modules.writing.quota import claim_attempt
from tests.billing.helpers import grant_plus
from tests.curriculum.done_helpers import done_all
from tests.curriculum.done_helpers import learner as sign_in
from tests.curriculum.sets_helpers import seed_sets, set_missions
from tests.writing.helpers import new_attempt


@pytest.fixture
async def learner(app, client):
    await seed_sets(app, {"A1": 2, "A2": 1})
    user_id, _ = await sign_in(client)
    async with app.state.sessionmaker() as session:
        await set_level(session, user_id, "A1", CHOSEN, app.state.clock())
    return user_id


async def _claim(app, user_id, task_id):
    async with app.state.sessionmaker() as session:
        return await claim_attempt(session, new_attempt(user_id, task_id=task_id), app.state.clock())


async def test_a_free_learner_may_write_in_the_first_set_as_often_as_they_like(app, learner):
    first, _ = await set_missions(app)
    await done_all(app, learner, first[:2])  # the writing step is next
    for _ in range(12):
        assert (await _claim(app, learner, first[2].writing_task_id)).counted_at is not None


async def test_a_free_learner_may_not_write_in_the_second_set(app, learner):
    _, second = await set_missions(app)
    with pytest.raises(QuotaUsed):
        await _claim(app, learner, second[2].writing_task_id)


async def test_off_path_writing_needs_plus(app, learner):
    a2 = (await set_missions(app, "A2"))[0]  # another level: off this learner's path
    with pytest.raises(QuotaUsed):
        await _claim(app, learner, a2[2].writing_task_id)
    await grant_plus(app, learner, app.state.clock())
    assert (await _claim(app, learner, a2[2].writing_task_id)).counted_at is not None


async def test_the_same_text_sent_twice_at_once_is_stored_once(app, learner):
    first, _ = await set_missions(app)
    await done_all(app, learner, first[:2])
    attempt = new_attempt(learner, task_id=first[2].writing_task_id)

    async def claim():
        async with app.state.sessionmaker() as session:
            return await claim_attempt(session, attempt, app.state.clock())

    results = await asyncio.gather(claim(), claim(), return_exceptions=True)
    assert [type(r).__name__ for r in results] == ["WritingAttempt", "WritingAttempt"]
