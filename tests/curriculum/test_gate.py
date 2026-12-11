"""The set gate: what a learner may start (docs/daily-sets-v1.md, "Limits")."""

from datetime import UTC, datetime, timedelta

from app.modules.curriculum.gate import start_refusal
from app.modules.placement.models import CHOSEN
from app.modules.placement.service import set_level
from tests.billing.helpers import grant_plus
from tests.curriculum.done_helpers import done, done_all, learner, make_vip
from tests.curriculum.sets_helpers import seed_sets, set_missions

DAYTIME = datetime(2026, 11, 18, 9, 0, tzinfo=UTC)
TOMORROW = datetime(2026, 11, 18, 19, 0, tzinfo=UTC)


async def placed(app, client, level="A1"):
    user_id, _ = await learner(client)
    async with app.state.sessionmaker() as session:
        await set_level(session, user_id, level, CHOSEN, DAYTIME)
    return user_id


async def refusal(app, user_id, now=DAYTIME, **target):
    async with app.state.sessionmaker() as session:
        return await start_refusal(session, user_id, now, **target)


async def test_free_learner_may_speak_in_set_one(app, client):
    await seed_sets(app, {"A1": 2})
    user_id = await placed(app, client)
    first, _ = await set_missions(app)
    await done_all(app, user_id, first[:2], DAYTIME)
    # A round goes read, write, speak.
    assert await refusal(app, user_id, writing_task_id=first[2].writing_task_id) is None
    await done(app, user_id, first[2], DAYTIME)
    assert await refusal(app, user_id, task_id=first[3].tilmate_task_id) is None


async def test_a_step_ahead_of_the_next_one_is_refused(app, client):
    """Missions go in their order (docs/daily-sets-v1.md): the step after `now` waits."""
    await seed_sets(app, {"A1": 1})
    user_id = await placed(app, client)
    (first,) = await set_missions(app)
    assert await refusal(app, user_id, task_id=first[3].tilmate_task_id) == "locked"
    assert await refusal(app, user_id, writing_task_id=first[2].writing_task_id) == "locked"


async def test_free_learner_is_refused_in_set_two(app, client):
    await seed_sets(app, {"A1": 2})
    user_id = await placed(app, client)
    first, second = await set_missions(app)
    await done_all(app, user_id, first, DAYTIME)
    assert await refusal(app, user_id, task_id=second[3].tilmate_task_id) == "plus"


async def test_free_practice_needs_plus(app, client):
    await seed_sets(app, {"A1": 1, "A2": 1})
    user_id = await placed(app, client)
    a2 = (await set_missions(app, "A2"))[0]
    assert await refusal(app, user_id, task_id=a2[3].tilmate_task_id) == "plus"
    await grant_plus(app, user_id, DAYTIME)
    assert await refusal(app, user_id, task_id=a2[3].tilmate_task_id) is None


async def test_a_set_not_reached_yet_is_refused(app, client):
    await seed_sets(app, {"A1": 2})
    user_id = await placed(app, client)
    await grant_plus(app, user_id, DAYTIME)
    _, second = await set_missions(app)
    assert await refusal(app, user_id, task_id=second[3].tilmate_task_id) == "locked"


async def test_tomorrow_set_is_refused_until_midnight(app, client):
    await seed_sets(app, {"A1": 2})
    user_id = await placed(app, client)
    await grant_plus(app, user_id, DAYTIME)
    first, second = await set_missions(app)
    await done_all(app, user_id, first, DAYTIME)
    assert await refusal(app, user_id, task_id=second[3].tilmate_task_id) == "tomorrow"
    await done_all(app, user_id, second[:3], TOMORROW)
    assert await refusal(app, user_id, TOMORROW, task_id=second[3].tilmate_task_id) is None


async def test_vip_may_start_anything(app, client):
    await seed_sets(app, {"A1": 2, "A2": 1})
    user_id = await placed(app, client)
    await make_vip(app, user_id)
    _, second = await set_missions(app)
    a2 = (await set_missions(app, "A2"))[0]
    assert await refusal(app, user_id, task_id=second[3].tilmate_task_id) is None
    assert await refusal(app, user_id, task_id=a2[3].tilmate_task_id) is None


async def test_retry_of_a_done_mission_is_allowed(app, client):
    await seed_sets(app, {"A1": 2})
    user_id = await placed(app, client)
    first, _ = await set_missions(app)
    await done(app, user_id, first[3], DAYTIME)
    assert await refusal(app, user_id, task_id=first[3].tilmate_task_id) is None


async def test_writing_in_an_open_set_is_never_daily_limited(app, client):
    await seed_sets(app, {"A1": 1})
    user_id = await placed(app, client)
    await grant_plus(app, user_id, DAYTIME)
    (first,) = await set_missions(app)
    for mission in [m for m in first if m.kind == "writing"]:
        await done(app, user_id, mission, DAYTIME)
        await done(app, user_id, mission, DAYTIME)
    assert await refusal(app, user_id, writing_task_id=first[2].writing_task_id) is None


async def test_a_learner_without_a_level_needs_plus(app, client):
    await seed_sets(app, {"A1": 1})
    user_id, _ = await learner(client)
    (first,) = await set_missions(app)
    assert await refusal(app, user_id, task_id=first[3].tilmate_task_id) == "plus"


async def test_nothing_done_today_skips_the_all_levels_check(app, client, monkeypatch):
    """The gate runs at every mission start: a learner who did nothing today cannot have passed a set
    today, so the query over every level is not needed."""
    from app.modules.curriculum import service

    await seed_sets(app, {"A1": 2})
    user_id = await placed(app, client)
    await grant_plus(app, user_id, DAYTIME)
    first, _ = await set_missions(app)
    await done_all(app, user_id, first[:3], DAYTIME - timedelta(days=1))

    async def never(*_args, **_kwargs):
        raise AssertionError("the all-levels check ran")

    monkeypatch.setattr(service, "_passed_today", never)
    assert await refusal(app, user_id, task_id=first[3].tilmate_task_id) is None


async def test_a_plus_learner_whose_start_was_not_recorded_may_still_speak(app, client):
    from app.modules.curriculum.gate import DbQuotaGate

    await seed_sets(app, {"A1": 1})
    user_id = await placed(app, client)
    await grant_plus(app, user_id, DAYTIME)
    (first,) = await set_missions(app)
    await done_all(app, user_id, first[:3], DAYTIME)
    gate = DbQuotaGate(app.state.sessionmaker, lambda: DAYTIME)

    assert await gate.claim(user_id, first[3].tilmate_task_id, None) is True
