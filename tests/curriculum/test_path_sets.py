"""The path as daily sets (docs/daily-sets-v1.md, "The path")."""

from tests.curriculum.done_helpers import done, done_all, ordered_learner
from tests.curriculum.sets_helpers import seed_sets, set_missions

WRITING = {"X-Uyren-Kinds": "writing"}


async def get_path(client, auth, level="A1"):
    response = await client.get(f"/v1/path?level={level}", headers={**auth, **WRITING})
    assert response.status_code == 200, response.text
    return response.json()["data"]


def states(unit):
    return [m["state"] for m in unit["missions"]]


async def test_a_set_passes_when_all_ten_are_done(app, client, monkeypatch):
    await seed_sets(app, {"A1": 2})
    user_id, auth = await ordered_learner(app, client, monkeypatch)
    first, _ = await set_missions(app)
    await done_all(app, user_id, first[:9])
    unit = (await get_path(client, auth))["units"][0]
    assert unit["passed"] is False
    await done(app, user_id, first[9])
    unit = (await get_path(client, auth))["units"][0]
    assert unit["passed"] is True and unit["done"] == unit["total"] == 10


async def test_the_next_set_opens_after_a_pass(app, client, monkeypatch):
    await seed_sets(app, {"A1": 2})
    user_id, auth = await ordered_learner(app, client, monkeypatch)
    first, second = await set_missions(app)
    path = await get_path(client, auth)
    assert path["units"][1]["open"] is False
    assert states(path["units"][1]) == ["locked"] * 10
    await done_all(app, user_id, first)
    path = await get_path(client, auth)
    assert path["units"][1]["open"] is True
    assert states(path["units"][1])[0] == "now"
    assert path["next"]["id"] == str(second[0].id)


async def test_old_progress_unlocks_up_to_the_furthest_set(app, client, monkeypatch):
    await seed_sets(app, {"A1": 3})
    user_id, auth = await ordered_learner(app, client, monkeypatch)
    first, second, third = await set_missions(app)
    await done(app, user_id, first[0])
    await done(app, user_id, third[2])  # done under an older path, now in the third set
    path = await get_path(client, auth)
    assert [u["open"] for u in path["units"]] == [True, True, True]
    # Steps go strictly in order from the first one not done; nothing done is lost, and the sets up to it
    # stay open so it can be seen.
    assert states(path["units"][0])[:3] == ["done", "now", "locked"]
    assert set(states(path["units"][1])) == {"locked"}
    assert states(path["units"][2])[:4] == ["locked", "locked", "done", "locked"]
    assert path["next"]["id"] == str(first[1].id)


async def test_rounds_are_numbered_per_kind(app, client, monkeypatch):
    await seed_sets(app, {"A1": 1})
    _, auth = await ordered_learner(app, client, monkeypatch)
    missions = (await get_path(client, auth))["units"][0]["missions"]
    assert [m["round"] for m in missions] == [None, 1, 1, 1, 2, 2, 2, 3, 3, 3]
    assert missions[0]["kind"] == "listening" and "duration_ms" in missions[0]


async def test_path_counts_done_and_total(app, client, monkeypatch):
    await seed_sets(app, {"A1": 2})
    user_id, auth = await ordered_learner(app, client, monkeypatch)
    first, _ = await set_missions(app)
    await done_all(app, user_id, first[:3])
    path = await get_path(client, auth)
    assert (path["done"], path["total"]) == (3, 20)


async def test_a_set_is_titled_after_its_clip(app, client, monkeypatch):
    await seed_sets(app, {"A1": 1})
    _, auth = await ordered_learner(app, client, monkeypatch)
    unit = (await get_path(client, auth))["units"][0]
    assert unit["title_en"] == unit["title_kk"] == unit["title_ru"] == "Title L-A1-01"
    assert unit["can_do_en"] == ""
