"""VIP opens everything (owner, 15 Dec 2026): every set and every mission of every level, a level chosen by
hand at any time, and the level check as often as wanted."""

from app.modules.curriculum.gate import DbQuotaGate
from app.modules.mission.script import PLACEMENT_TASK_ID
from tests.curriculum.done_helpers import done, learner, make_vip
from tests.curriculum.sets_helpers import seed_sets, set_missions
from tests.placement.test_level_and_finish import placement_run

WRITING = {"X-Uyren-Kinds": "writing"}


async def _path(client, auth, level="A1"):
    response = await client.get(f"/v1/path?level={level}", headers={**auth, **WRITING})
    assert response.status_code == 200, response.text
    return response.json()["data"]


def _states(unit):
    return [m["state"] for m in unit["missions"]]


async def test_vip_path_has_every_set_and_mission_open(app, client):
    await seed_sets(app, {"A1": 3})
    user_id, auth = await learner(client)
    await make_vip(app, user_id)
    first, _, third = await set_missions(app)
    await done(app, user_id, first[0])
    await done(app, user_id, third[2])

    path = await _path(client, auth)

    assert [u["open"] for u in path["units"]] == [True, True, True]
    assert [u["lock"] for u in path["units"]] == [None, None, None]
    assert _states(path["units"][0])[:3] == ["done", "now", "open"]
    assert set(_states(path["units"][1])) == {"open"}
    assert _states(path["units"][2])[:3] == ["open", "open", "done"]
    assert path["next"]["id"] == str(first[1].id)


async def test_vip_may_start_a_mission_far_ahead(app, client):
    await seed_sets(app, {"A1": 3})
    user_id, _ = await learner(client)
    await make_vip(app, user_id)
    *_, third = await set_missions(app)
    gate = DbQuotaGate(app.state.sessionmaker, app.state.clock)

    assert await gate.allows(user_id, third[5].tilmate_task_id) is True


async def test_a_learner_without_vip_still_goes_in_order(app, client):
    await seed_sets(app, {"A1": 2})
    _, auth = await learner(client)

    path = await _path(client, auth)

    assert "open" not in _states(path["units"][0])
    assert path["units"][1]["open"] is False


async def test_vip_may_change_level_any_time(app, client):
    user_id, auth = await learner(client)
    await make_vip(app, user_id)

    first = await client.put("/v1/level", json={"level": "B1"}, headers=auth)
    second = await client.put("/v1/level", json={"level": "A2"}, headers=auth)
    third = await client.put("/v1/level", json={"level": "C1"}, headers=auth)

    assert first.status_code == second.status_code == third.status_code == 200
    data = third.json()["data"]
    assert (data["level"], data["source"], data["can_choose"]) == ("C1", "chosen", True)


async def test_vip_level_check_has_no_daily_limit(app, client):
    user_id, auth = await learner(client)
    await make_vip(app, user_id)
    gate = DbQuotaGate(app.state.sessionmaker, app.state.clock)
    await placement_run(app, user_id)
    app.state.clock.advance(minutes=10)
    await placement_run(app, user_id)

    assert await gate.allows(user_id, PLACEMENT_TASK_ID) is True
    level = (await client.get("/v1/level", headers=auth)).json()["data"]
    assert level["placement_available"] is True
