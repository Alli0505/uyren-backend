"""One new set a day; free learners have the first set; VIP has everything (daily-sets-v1, "Limits")."""

from datetime import UTC, datetime, timedelta

from tests.billing.helpers import grant_plus
from tests.curriculum.done_helpers import done, done_all, learner, make_vip
from tests.curriculum.sets_helpers import seed_sets, set_missions

WRITING = {"X-Uyren-Kinds": "writing"}
# Almaty is UTC+5: 14:00 local.
DAYTIME = datetime(2026, 11, 18, 9, 0, tzinfo=UTC)
NEXT_MIDNIGHT = "2026-11-18T19:00:00+00:00"


async def get_path(client, auth, level="A1"):
    response = await client.get(f"/v1/path?level={level}", headers={**auth, **WRITING})
    assert response.status_code == 200, response.text
    return response.json()["data"]


def locks(path):
    return [u["lock"] for u in path["units"]]


async def test_free_learner_has_only_the_first_set(app, client, clock):
    clock.now = DAYTIME
    await seed_sets(app, {"A1": 3})
    _, auth = await learner(client)
    path = await get_path(client, auth)
    assert locks(path) == [None, "plus", "plus"]


async def test_free_learner_who_passed_set_one_meets_plus_not_tomorrow(app, client, clock):
    clock.now = DAYTIME
    await seed_sets(app, {"A1": 2})
    user_id, auth = await learner(client)
    first, _ = await set_missions(app)
    await done_all(app, user_id, first)
    path = await get_path(client, auth)
    assert locks(path) == [None, "plus"]
    assert path["next"] is None
    assert {m["state"] for m in path["units"][1]["missions"]} == {"locked"}


async def test_plus_learner_waits_for_tomorrow_after_a_pass(app, client, clock):
    clock.now = DAYTIME
    await seed_sets(app, {"A1": 2})
    user_id, auth = await learner(client)
    await grant_plus(app, user_id, clock.now)
    first, _ = await set_missions(app)
    await done_all(app, user_id, first)
    path = await get_path(client, auth)
    second = path["units"][1]
    assert (second["lock"], second["opens_at"]) == ("tomorrow", NEXT_MIDNIGHT)
    assert {m["state"] for m in second["missions"]} == {"locked"}
    assert path["next"] is None
    clock.now = datetime(2026, 11, 18, 19, 0, tzinfo=UTC)  # midnight in Almaty
    _, auth = await learner(client)  # the clock moved past the token's life
    path = await get_path(client, auth)
    assert locks(path) == [None, None]
    assert path["next"]["state"] == "now"


async def test_set_passed_after_midnight_opens_next_midnight(app, client, clock):
    await seed_sets(app, {"A1": 3})
    user_id, auth = await learner(client)
    await grant_plus(app, user_id, DAYTIME, days=60)
    first, second, _ = await set_missions(app)
    # Set 1 started 23:50 local on the 17th, passed 00:20 on the 18th.
    await done_all(app, user_id, first[:9], datetime(2026, 11, 17, 18, 50, tzinfo=UTC))
    await done(app, user_id, first[9], datetime(2026, 11, 17, 19, 20, tzinfo=UTC))
    clock.now = datetime(2026, 11, 17, 19, 30, tzinfo=UTC)
    _, auth = await learner(client)
    path = await get_path(client, auth)
    assert path["units"][1]["lock"] == "tomorrow"
    assert path["units"][1]["opens_at"] == NEXT_MIDNIGHT
    # Set 2 passed at 23:50 on the 18th: set 3 opens at midnight, not before.
    clock.now = datetime(2026, 11, 18, 19, 0, tzinfo=UTC)
    await done_all(app, user_id, second, datetime(2026, 11, 18, 18, 50, tzinfo=UTC))
    clock.now = datetime(2026, 11, 18, 18, 55, tzinfo=UTC)
    _, auth = await learner(client)
    assert locks(await get_path(client, auth))[2] == "tomorrow"
    clock.now = datetime(2026, 11, 18, 19, 0, tzinfo=UTC)
    assert locks(await get_path(client, auth))[2] is None


async def test_a_started_set_is_never_tomorrow_locked(app, client, clock):
    clock.now = DAYTIME
    await seed_sets(app, {"A1": 2})
    user_id, auth = await learner(client)
    await grant_plus(app, user_id, clock.now)
    first, second = await set_missions(app)
    await done(app, user_id, second[0], clock.now - timedelta(days=2))  # from an older path
    await done_all(app, user_id, first)
    assert locks(await get_path(client, auth)) == [None, None]


async def test_vip_has_no_locks(app, client, clock):
    clock.now = DAYTIME
    await seed_sets(app, {"A1": 3})
    user_id, auth = await learner(client)
    await make_vip(app, user_id)
    first, second, _ = await set_missions(app)
    await done_all(app, user_id, first)
    await done_all(app, user_id, second)
    path = await get_path(client, auth)
    assert locks(path) == [None, None, None]
    assert path["next"]["state"] == "now"


async def test_lapsed_plus_keeps_done_missions_done(app, client, clock):
    clock.now = DAYTIME
    await seed_sets(app, {"A1": 2})
    user_id, auth = await learner(client)
    await grant_plus(app, user_id, clock.now - timedelta(days=40), days=10)  # ended 30 days ago
    first, second = await set_missions(app)
    await done_all(app, user_id, first, clock.now - timedelta(days=35))
    await done(app, user_id, second[0], clock.now - timedelta(days=34))
    path = await get_path(client, auth)
    assert locks(path) == [None, "plus"]
    assert [m["state"] for m in path["units"][1]["missions"]][:2] == ["done", "locked"]
