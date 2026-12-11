"""The mission socket's gate: the set rules (docs/daily-sets-v1.md) at start and at the first turn."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.modules.curriculum.gate import DbQuotaGate
from app.modules.mission.runs import MissionRun, record_start
from app.modules.placement.models import CHOSEN
from app.modules.placement.service import set_level
from tests.billing.helpers import TASKS, grant_plus
from tests.curriculum.done_helpers import done_all, learner
from tests.curriculum.sets_helpers import publish_sets, seed_content, set_missions

NOW = datetime(2026, 11, 18, 9, 0, tzinfo=UTC)  # 14:00 in Almaty


def gate(app):
    return DbQuotaGate(app.state.sessionmaker, app.state.clock)


async def placed_learner(app, client, sets=2):
    await seed_content(app, {"A1": sets})
    await publish_sets(app)
    user_id, _ = await learner(client)
    async with app.state.sessionmaker() as session:
        await set_level(session, user_id, "A1", CHOSEN, NOW)
    return user_id


async def unspoken_run(app, user_id, task_id):
    async with app.state.sessionmaker() as session:
        return await record_start(session, user_id, None, task_id, now=NOW)


async def counted_at(app, run_id):
    async with app.state.sessionmaker() as session:
        return await session.scalar(select(MissionRun.counted_at).where(MissionRun.id == run_id))


async def test_a_free_learner_may_speak_in_the_first_set(app, client):
    user_id = await placed_learner(app, client)
    first, _ = await set_missions(app)
    await done_all(app, user_id, first[:3])  # the speaking step is next
    task_id = first[3].tilmate_task_id
    run_id = await unspoken_run(app, user_id, task_id)

    assert await gate(app).allows(user_id, task_id) is True
    assert await gate(app).claim(user_id, task_id, run_id) is True
    assert await counted_at(app, run_id) == NOW
    assert await gate(app).claim(user_id, task_id, run_id) is True  # the same run may claim again


async def test_a_free_learner_may_speak_their_first_set_again_and_again(app, client):
    user_id = await placed_learner(app, client)
    first, _ = await set_missions(app)
    await done_all(app, user_id, first[:3])
    for _ in range(3):
        run_id = await unspoken_run(app, user_id, first[3].tilmate_task_id)
        assert await gate(app).claim(user_id, first[3].tilmate_task_id, run_id) is True


async def test_the_second_set_needs_plus(app, client):
    user_id = await placed_learner(app, client)
    _, second = await set_missions(app)
    task_id = second[3].tilmate_task_id
    run_id = await unspoken_run(app, user_id, task_id)

    assert await gate(app).allows(user_id, task_id) is False
    assert await gate(app).claim(user_id, task_id, run_id) is False
    assert await counted_at(app, run_id) is None


async def test_free_practice_needs_plus_and_expired_plus_is_free(app, client):
    user_id = await placed_learner(app, client)
    practice = (await set_missions(app))[1][6].tilmate_task_id  # in set 2: not open to a free learner
    await grant_plus(app, user_id, NOW - timedelta(days=40), days=30)

    assert await gate(app).allows(user_id, practice) is False

    await grant_plus(app, user_id, NOW)

    assert await gate(app).allows(user_id, TASKS[0]) is True  # not on the path at all


async def test_a_run_that_was_never_recorded_cannot_claim(app, client):
    user_id = await placed_learner(app, client)
    first, _ = await set_missions(app)

    assert await gate(app).claim(user_id, first[3].tilmate_task_id, None) is False
