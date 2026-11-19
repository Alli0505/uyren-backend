"""The free tier: one spoken mission per Kazakhstan day, unlimited with Plus."""

import asyncio
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.modules.billing.quota import MAX_TRIES_PER_MISSION, DbQuotaGate
from app.modules.mission.runs import MissionRun, record_start
from tests.assessment.helpers import signed_in
from tests.billing.helpers import TASKS, grant_plus, run_at, seed_tasks

NOW = datetime(2026, 11, 18, 9, 0, tzinfo=UTC)  # 14:00 in Almaty; the Almaty day began at 19:00 UTC
OTHER = TASKS[1]


def gate(app, limit=1):
    return DbQuotaGate(app.state.sessionmaker, app.state.clock, daily_limit=limit)


async def learner(app, client, sender):
    await seed_tasks(app)
    user_id, _ = await signed_in(client, sender)
    return user_id


async def unspoken_run(app, user_id, task_id):
    async with app.state.sessionmaker() as session:
        return await record_start(session, user_id, None, task_id, now=NOW)


async def counted_at(app, run_id):
    async with app.state.sessionmaker() as session:
        return await session.scalar(select(MissionRun.counted_at).where(MissionRun.id == run_id))


async def test_a_new_free_learner_may_start_a_mission(app, client, sender):
    user_id = await learner(app, client, sender)

    assert await gate(app).allows(user_id, TASKS[0]) is True


async def test_a_spoken_mission_today_uses_the_free_mission(app, client, sender):
    user_id = await learner(app, client, sender)
    await run_at(app, user_id, NOW - timedelta(hours=2), finished=True)

    assert await gate(app).allows(user_id, OTHER) is False
    assert await gate(app).allows(user_id, TASKS[0]) is False  # finished: no replay of the same one


async def test_a_mission_dropped_before_the_learner_spoke_costs_nothing(app, client, sender):
    user_id = await learner(app, client, sender)
    await run_at(app, user_id, NOW - timedelta(hours=1), spoke=False)

    assert await gate(app).allows(user_id, OTHER) is True


async def test_a_cut_off_mission_may_be_tried_again_a_few_times(app, client, sender):
    user_id = await learner(app, client, sender)
    for _ in range(MAX_TRIES_PER_MISSION - 1):
        await run_at(app, user_id, NOW - timedelta(minutes=10))

    assert await gate(app).allows(user_id, TASKS[0]) is True
    assert await gate(app).allows(user_id, OTHER) is False

    await run_at(app, user_id, NOW - timedelta(minutes=5))  # the last allowed try, cut off again

    assert await gate(app).allows(user_id, TASKS[0]) is False


async def test_finishing_a_cut_off_mission_ends_its_replays(app, client, sender):
    user_id = await learner(app, client, sender)
    await run_at(app, user_id, NOW - timedelta(minutes=10))
    await run_at(app, user_id, NOW - timedelta(minutes=5), finished=True)

    assert await gate(app).allows(user_id, TASKS[0]) is False


async def test_the_day_turns_at_midnight_in_almaty(app, client, sender):
    user_id = await learner(app, client, sender)
    await run_at(app, user_id, datetime(2026, 11, 17, 18, 30, tzinfo=UTC), finished=True)  # 23:30 Almaty

    assert await gate(app).allows(user_id, OTHER) is True

    await run_at(app, user_id, datetime(2026, 11, 17, 19, 30, tzinfo=UTC), finished=True)  # 00:30 Almaty

    assert await gate(app).allows(user_id, OTHER) is False


async def test_plus_learners_have_no_daily_limit(app, client, sender):
    user_id = await learner(app, client, sender)
    for hours in (1, 2, 3):
        await run_at(app, user_id, NOW - timedelta(hours=hours), finished=True)
    await grant_plus(app, user_id, NOW)
    run_id = await unspoken_run(app, user_id, OTHER)

    assert await gate(app).allows(user_id, OTHER) is True
    assert await gate(app).claim(user_id, OTHER, run_id) is True
    assert await counted_at(app, run_id) == NOW


async def test_expired_plus_falls_back_to_the_free_limit(app, client, sender):
    user_id = await learner(app, client, sender)
    await run_at(app, user_id, NOW - timedelta(hours=1), finished=True)
    await grant_plus(app, user_id, NOW - timedelta(days=40), days=30)

    assert await gate(app).allows(user_id, OTHER) is False


async def test_the_first_turn_claims_the_slot_for_the_run(app, client, sender):
    user_id = await learner(app, client, sender)
    run_id = await unspoken_run(app, user_id, TASKS[0])

    assert await gate(app).claim(user_id, TASKS[0], run_id) is True
    assert await counted_at(app, run_id) == NOW
    assert await gate(app).claim(user_id, TASKS[0], run_id) is True  # the same run may claim again
    assert await gate(app).allows(user_id, OTHER) is False


async def test_two_missions_opened_together_cannot_both_be_spoken(app, client, sender):
    user_id = await learner(app, client, sender)
    first = await unspoken_run(app, user_id, TASKS[0])
    second = await unspoken_run(app, user_id, OTHER)

    results = await asyncio.gather(
        gate(app).claim(user_id, TASKS[0], first), gate(app).claim(user_id, OTHER, second)
    )

    assert sorted(results) == [False, True]


async def test_a_free_run_that_was_never_recorded_cannot_claim(app, client, sender):
    user_id = await learner(app, client, sender)

    assert await gate(app).claim(user_id, TASKS[0], None) is False


async def test_another_learners_runs_do_not_count(app, client, sender):
    user_id = await learner(app, client, sender)
    stranger, _ = await signed_in(client, sender, phone="+77019998877")
    await run_at(app, stranger, NOW - timedelta(hours=1), finished=True)

    assert await gate(app).allows(user_id, OTHER) is True


async def test_a_higher_limit_allows_more_missions(app, client, sender):
    user_id = await learner(app, client, sender)
    await run_at(app, user_id, NOW - timedelta(hours=1), finished=True)

    assert await gate(app, limit=2).allows(user_id, OTHER) is True
