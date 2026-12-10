from datetime import timedelta

from sqlalchemy import update

from app.modules.mission.runs import MissionRun, TurnRecord, record_finish, record_start, record_turn
from tests.assessment.helpers import signed_in
from tests.curriculum.done_helpers import done, done_all
from tests.curriculum.sets_helpers import seed_sets, set_missions
from tests.progress.test_progress_api import NOW


async def curriculum(app):
    """Two A1 sets; returns their missions, set by set."""
    await seed_sets(app, {"A1": 2})
    return await set_missions(app)


async def finish(app, user_id, mission, when, texts=("Hello there my friend",), langs=None):
    async with app.state.sessionmaker() as session:
        run_id = await record_start(session, user_id, mission.id, mission.tilmate_task_id, now=when)
        for i, text in enumerate(texts, start=1):
            key = await app.state.audio_store.save_turn(run_id, i, b"RIFF")
            record = TurnRecord(i, f"p{i}", text, langs or {"en": 1.0}, langs is not None, True, 2000)
            await record_turn(session, run_id, record, key, now=when)
        await record_finish(session, run_id, len(texts), ["p1"], 3, now=when)
        await session.execute(update(MissionRun).where(MissionRun.id == run_id).values(finished_at=when))
        await session.commit()
    return run_id


async def test_path_units_say_whether_they_are_passed(app, client):
    first, _ = await curriculum(app)
    user_id, headers = await signed_in(client)
    await done_all(app, user_id, first)

    path = (await client.get("/v1/path?level=A1", headers=headers)).json()["data"]

    assert [u["passed"] for u in path["units"]] == [True, False]


async def test_level_progress_counts_passed_units(app, client):
    first, _ = await curriculum(app)
    user_id, headers = await signed_in(client)
    await done_all(app, user_id, first)

    level = (await client.get("/v1/progress?level=A1", headers=headers)).json()["data"]["level"]

    assert (level["units_passed"], level["units_total"], level["completed"], level["next"]) == (
        1,
        2,
        False,
        "A2",
    )
    assert (level["missions_done"], level["missions_total"]) == (10, 20)
    assert level["clips"] is None


def speaking(sets):
    return [m for missions in sets for m in missions if m.kind == "task"]


async def finish_the_rest(app, user_id, sets, keep):
    """A level is complete when every mission is done: finishes all but `keep`, speaking in Kazakh (never a
    clip)."""
    when = NOW - timedelta(days=10)
    for mission in (m for missions in sets for m in missions if m not in keep):
        if mission.kind == "task":
            await finish(app, user_id, mission, when, texts=("сәлем",), langs={"kk": 1.0})
        else:
            await done(app, user_id, mission, when)


async def test_a_completed_level_offers_first_and_latest_clips(app, client):
    sets = await curriculum(app)
    one, two, *_, last = speaking(sets)
    user_id, headers = await signed_in(client)
    await finish_the_rest(app, user_id, sets, keep=[one, two, last])
    first = await finish(
        app,
        user_id,
        one,
        NOW - timedelta(days=20),
        texts=("мен", "Hi I am Ali"),
        langs=None,
    )
    await finish(app, user_id, two, NOW - timedelta(days=3))
    latest = await finish(app, user_id, last, NOW, texts=("Hello, I would like some tea please",))

    level = (await client.get("/v1/progress?level=A1", headers=headers)).json()["data"]["level"]

    assert level["completed"] is True and level["units_passed"] == 2
    assert level["clips"]["first"]["run_id"] == str(first) and level["clips"]["first"]["date"] == "2026-10-29"
    assert level["clips"]["latest"] == {"run_id": str(latest), "index": 1, "date": "2026-11-18"}
    audio = await client.get(
        f"/v1/runs/{first}/turns/{level['clips']['first']['index']}/audio", headers=headers
    )
    assert audio.status_code == 200


async def test_clips_skip_non_english_turns(app, client):
    sets = await curriculum(app)
    one, two, *_, last = speaking(sets)
    user_id, headers = await signed_in(client)
    await finish_the_rest(app, user_id, sets, keep=[one, two, last])
    await finish(
        app,
        user_id,
        two,
        NOW - timedelta(days=2),
        texts=("мен шай", "сәлем"),
        langs={"kk": 1.0},
    )
    await finish(app, user_id, one, NOW - timedelta(days=1), texts=("Hello my name is Ali",))
    await finish(app, user_id, last, NOW)

    clips = (await client.get("/v1/progress?level=A1", headers=headers)).json()["data"]["level"]["clips"]

    assert clips["first"]["date"] == "2026-11-17"
