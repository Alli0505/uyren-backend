"""How a level changes (owner, 8 Dec 2026): the level check sets it, finishing every mission of the level's
path moves it up, and choosing by hand works only the first time (onboarding)."""

from sqlalchemy import select

from app.modules.content.sync import sync_speaking
from app.modules.curriculum.service import create_draft_from_mirror, publish
from app.modules.placement.models import LearnerLevel
from tests.content.fixtures import task
from tests.content.test_sync import StubClient
from tests.curriculum.test_path import curriculum, user  # noqa: F401 (fixture)
from tests.curriculum.test_path_comprehension import _answer, _speak, mixed_path  # noqa: F401 (fixture)
from tests.placement.test_level_and_finish import placement_run

A1_TASKS = [f"S-A1-FA-{i:02d}" for i in range(1, 6)] + [f"S-A1-FO-{i:02d}" for i in range(1, 6)]
KINDS = {"X-Uyren-Kinds": "writing"}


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


async def test_finishing_every_mission_of_the_level_moves_it_up_once(app, client, curriculum):  # noqa: F811
    user_id, headers = await user(client)
    await _choose(client, headers, "A1")
    for task_id in A1_TASKS[:-1]:
        await _speak(app, user_id, task_id)
    before = (await client.get("/v1/path?level=A1", headers={**headers, **KINDS})).json()["data"]
    app.state.clock.advance(minutes=3)
    await _speak(app, user_id, A1_TASKS[-1])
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


async def test_the_level_and_progress_reads_move_it_up_too(app, client, curriculum):  # noqa: F811
    user_id, headers = await user(client)
    await _choose(client, headers, "A1")
    for task_id in A1_TASKS:
        await _speak(app, user_id, task_id)

    level = await _level(client, headers)
    progress = (await client.get("/v1/progress?level=A1", headers=headers)).json()["data"]

    assert (level["level"], level["source"]) == ("A2", "path_completed")
    assert progress["learner_level"]["level"] == "A2" and progress["level"]["completed"] is True


async def test_a_learner_without_a_level_is_not_given_one(app, client, curriculum):  # noqa: F811
    user_id, headers = await user(client)
    for task_id in A1_TASKS:
        await _speak(app, user_id, task_id)

    path = (await client.get("/v1/path?level=A1", headers=headers)).json()["data"]

    assert path["learner_level"] == {"level": None, "source": None, "updated_at": None}


async def test_listening_and_reading_missions_count_too(app, client, mixed_path):  # noqa: F811
    user_id, headers = await user(client)
    await _choose(client, headers, "A1")
    for task_id in A1_TASKS:
        await _speak(app, user_id, task_id)
    for source, item_id in (("listening", "L-A1-01"), ("reading", "R-A1-01"), ("listening", "L-A1-02")):
        await _answer(app, user_id, source, item_id)
    assert (await _level(client, headers))["level"] == "A1"  # one reading mission is still open

    await _answer(app, user_id, "reading", "R-A1-02")

    assert (await _level(client, headers))["level"] == "A2"


async def test_progress_calls_a_level_complete_only_when_it_moves_up(app, client, mixed_path):  # noqa: F811
    # Review finding: every checkpoint passed but a reading mission still open showed «Level complete» and a
    # «Next level» button that could not move the learner.
    user_id, headers = await user(client)
    await _choose(client, headers, "A1")
    for task_id in A1_TASKS:
        await _speak(app, user_id, task_id)
    for source, item_id in (("listening", "L-A1-01"), ("reading", "R-A1-01"), ("listening", "L-A1-02")):
        await _answer(app, user_id, source, item_id)

    level = (await client.get("/v1/progress?level=A1", headers=headers)).json()["data"]["level"]
    assert level["completed"] is False

    await _answer(app, user_id, "reading", "R-A1-02")

    level = (await client.get("/v1/progress?level=A1", headers=headers)).json()["data"]["level"]
    assert level["completed"] is True


async def test_the_last_level_stays_and_levels_already_finished_are_passed_through(app, client):
    rows = [
        task(f"S-{level}-FA-{i:02d}", level=level, theme="Family & people", type_ord=i)
        for level in ("B2", "C1")
        for i in range(1, 3)
    ]
    async with app.state.sessionmaker() as session:
        await sync_speaking(session, StubClient("s1", rows), now=app.state.clock())
        version = await create_draft_from_mirror(session, label="top", now=app.state.clock())
        await publish(session, version.id, now=app.state.clock())
    user_id, headers = await user(client)
    await _choose(client, headers, "B2")
    for row in rows:
        await _speak(app, user_id, row["id"])

    level = await _level(client, headers)

    assert (level["level"], level["source"]) == ("C1", "path_completed")
    async with app.state.sessionmaker() as session:
        assert await session.scalar(select(LearnerLevel.level)) == "C1"
