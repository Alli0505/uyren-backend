"""How a level changes (owner, 8 Dec 2026): the level check sets it, finishing every mission of the level's
path moves it up, and choosing by hand works only the first time (onboarding)."""

import pytest
from sqlalchemy import select

from app.modules.placement.models import LearnerLevel
from tests.curriculum.done_helpers import done, done_all
from tests.curriculum.sets_helpers import seed_sets, set_missions
from tests.curriculum.test_path import user
from tests.placement.test_level_and_finish import placement_run

KINDS = {"X-Uyren-Kinds": "writing"}


@pytest.fixture
async def curriculum(app):
    """A1 has one set of ten missions."""
    await seed_sets(app, {"A1": 1})


async def _a1(app):
    return [m for missions in await set_missions(app, "A1") for m in missions]


async def _choose(client, headers, level):
    return await client.put("/v1/level", json={"level": level}, headers=headers)


async def _level(client, headers):
    return (await client.get("/v1/level", headers=headers)).json()["data"]


async def test_the_first_choice_is_kept_and_a_later_one_is_refused(client):
    _, headers = await user(client)
    assert (await _level(client, headers))["can_choose"] is True

    first = await _choose(client, headers, "A2")
    change = await _choose(client, headers, "B2")

    assert first.status_code == 200 and first.json()["data"]["can_choose"] is False
    assert change.status_code == 409 and change.json()["error"]["code"] == "level_locked"
    level = await _level(client, headers)
    assert (level["level"], level["source"], level["can_choose"]) == ("A2", "chosen", False)


async def test_sending_the_same_first_choice_again_is_not_a_change(client):
    _, headers = await user(client)
    first = (await _choose(client, headers, "A2")).json()["data"]

    again = await _choose(client, headers, "A2")

    assert again.status_code == 200 and again.json()["data"]["updated_at"] == first["updated_at"]


async def test_the_level_check_still_sets_a_level_that_was_chosen(app, client):
    user_id, headers = await user(client)
    await _choose(client, headers, "A1")
    app.state.clock.advance(minutes=5)

    await placement_run(app, user_id)

    level = await _level(client, headers)
    assert (level["level"], level["source"]) == ("B1", "placement")
    assert (await _choose(client, headers, "C1")).status_code == 409


async def test_finishing_every_mission_of_the_level_moves_it_up_once(app, client, curriculum):
    user_id, headers = await user(client)
    await _choose(client, headers, "A1")
    missions = await _a1(app)
    await done_all(app, user_id, missions[:-1])
    before = (await client.get("/v1/path?level=A1", headers={**headers, **KINDS})).json()["data"]
    app.state.clock.advance(minutes=3)
    await done(app, user_id, missions[-1])
    moved_at = app.state.clock().isoformat()

    after = (await client.get("/v1/path?level=A1", headers={**headers, **KINDS})).json()["data"]
    app.state.clock.advance(minutes=3)
    again = (await client.get("/v1/path?level=A1", headers={**headers, **KINDS})).json()["data"]

    assert before["learner_level"]["level"] == "A1" and before["learner_level"]["source"] == "chosen"
    moved = {"level": "A2", "source": "path_completed", "updated_at": moved_at}
    assert (
        after["learner_level"] == moved and again["learner_level"] == moved
    )  # the second read changes nothing
    assert after["level"] == "A1"  # the path asked for is still the one returned
    assert (await _level(client, headers))["level"] == "A2"


async def test_the_level_and_progress_reads_move_it_up_too(app, client, curriculum):
    user_id, headers = await user(client)
    await _choose(client, headers, "A1")
    await done_all(app, user_id, await _a1(app))

    level = await _level(client, headers)
    progress = (await client.get("/v1/progress?level=A1", headers=headers)).json()["data"]

    assert (level["level"], level["source"]) == ("A2", "path_completed")
    assert progress["learner_level"]["level"] == "A2" and progress["level"]["completed"] is True


async def test_a_learner_without_a_level_is_not_given_one(app, client, curriculum):
    user_id, headers = await user(client)
    await done_all(app, user_id, await _a1(app))

    path = (await client.get("/v1/path?level=A1", headers=headers)).json()["data"]

    assert path["learner_level"] == {"level": None, "source": None, "updated_at": None}


async def test_a_mission_left_open_behind_the_learner_still_holds_the_level(app, client, curriculum):
    user_id, headers = await user(client)
    await _choose(client, headers, "A1")
    listening, *rest = await _a1(app)
    await done_all(app, user_id, rest)
    assert (await _level(client, headers))["level"] == "A1"  # the listening mission is still open

    await done(app, user_id, listening)

    assert (await _level(client, headers))["level"] == "A2"


async def test_progress_calls_a_level_complete_only_when_it_moves_up(app, client, curriculum):
    # Review finding: every checkpoint passed but a reading mission still open showed «Level complete» and a
    # «Next level» button that could not move the learner.
    user_id, headers = await user(client)
    await _choose(client, headers, "A1")
    missions = await _a1(app)
    reading = missions[1]
    await done_all(app, user_id, [m for m in missions if m is not reading])

    level = (await client.get("/v1/progress?level=A1", headers=headers)).json()["data"]["level"]
    assert level["completed"] is False

    await done(app, user_id, reading)

    level = (await client.get("/v1/progress?level=A1", headers=headers)).json()["data"]["level"]
    assert level["completed"] is True


async def test_the_last_level_stays_and_levels_already_finished_are_passed_through(app, client):
    await seed_sets(app, {"B2": 1, "C1": 1})
    user_id, headers = await user(client)
    await _choose(client, headers, "B2")
    for level in ("B2", "C1"):
        await done_all(app, user_id, (await set_missions(app, level))[0])

    level = await _level(client, headers)

    assert (level["level"], level["source"]) == ("C1", "path_completed")
    async with app.state.sessionmaker() as session:
        assert await session.scalar(select(LearnerLevel.level)) == "C1"
