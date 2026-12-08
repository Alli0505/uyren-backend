from datetime import timedelta

from sqlalchemy import select, update

from app.modules.content.sync import sync_speaking
from app.modules.curriculum.models import Mission, Unit
from app.modules.curriculum.service import create_draft_from_mirror, publish, published_version
from app.modules.mission.runs import MissionRun, TurnRecord, record_finish, record_start, record_turn
from tests.assessment.helpers import signed_in
from tests.content.fixtures import task
from tests.content.test_sync import StubClient
from tests.progress.test_progress_api import NOW


async def curriculum(app):
    rows = [task(f"S-A1-FA-{i:02d}", theme="Family & people", type_ord=i) for i in range(1, 6)]
    rows += [task(f"S-A1-FO-{i:02d}", theme="Food & drink", type_ord=i) for i in range(1, 6)]
    async with app.state.sessionmaker() as session:
        await sync_speaking(session, StubClient("s1", rows), now=NOW)
        version = await create_draft_from_mirror(session, label="t", now=NOW)
        await publish(session, version.id, now=NOW)
        version = await published_version(session)
        query = select(Mission).join(Unit, Unit.id == Mission.unit_id).where(Unit.version_id == version.id)
        return {m.tilmate_task_id: m for m in (await session.scalars(query)).all()}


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
    missions = await curriculum(app)
    user_id, headers = await signed_in(client)
    await finish(app, user_id, missions["S-A1-FA-05"], NOW)

    path = (await client.get("/v1/path?level=A1", headers=headers)).json()["data"]

    assert [u["passed"] for u in path["units"]] == [True, False]


async def test_level_progress_counts_passed_units(app, client):
    missions = await curriculum(app)
    user_id, headers = await signed_in(client)
    await finish(app, user_id, missions["S-A1-FA-05"], NOW)

    level = (await client.get("/v1/progress?level=A1", headers=headers)).json()["data"]["level"]

    assert (level["units_passed"], level["units_total"], level["completed"], level["next"]) == (
        1,
        2,
        False,
        "A2",
    )
    assert level["clips"] is None


async def finish_the_rest(app, user_id, missions, keep):
    """A level is complete when every mission is done: finishes all but `keep`, in Kazakh (never a clip)."""
    for task_id, mission in missions.items():
        if task_id not in keep:
            await finish(app, user_id, mission, NOW - timedelta(days=10), texts=("сәлем",), langs={"kk": 1.0})


async def test_a_completed_level_offers_first_and_latest_clips(app, client):
    missions = await curriculum(app)
    user_id, headers = await signed_in(client)
    await finish_the_rest(app, user_id, missions, keep={"S-A1-FA-01", "S-A1-FA-05", "S-A1-FO-05"})
    first = await finish(
        app,
        user_id,
        missions["S-A1-FA-01"],
        NOW - timedelta(days=20),
        texts=("мен", "Hi I am Ali"),
        langs=None,
    )
    await finish(app, user_id, missions["S-A1-FA-05"], NOW - timedelta(days=3))
    latest = await finish(
        app, user_id, missions["S-A1-FO-05"], NOW, texts=("Hello, I would like some tea please",)
    )

    level = (await client.get("/v1/progress?level=A1", headers=headers)).json()["data"]["level"]

    assert level["completed"] is True and level["units_passed"] == 2
    assert level["clips"]["first"]["run_id"] == str(first) and level["clips"]["first"]["date"] == "2026-10-29"
    assert level["clips"]["latest"] == {"run_id": str(latest), "index": 1, "date": "2026-11-18"}
    audio = await client.get(
        f"/v1/runs/{first}/turns/{level['clips']['first']['index']}/audio", headers=headers
    )
    assert audio.status_code == 200


async def test_clips_skip_non_english_turns(app, client):
    missions = await curriculum(app)
    user_id, headers = await signed_in(client)
    await finish_the_rest(app, user_id, missions, keep={"S-A1-FA-01", "S-A1-FA-05", "S-A1-FO-05"})
    await finish(
        app,
        user_id,
        missions["S-A1-FA-05"],
        NOW - timedelta(days=2),
        texts=("мен шай", "сәлем"),
        langs={"kk": 1.0},
    )
    await finish(
        app, user_id, missions["S-A1-FA-01"], NOW - timedelta(days=1), texts=("Hello my name is Ali",)
    )
    await finish(app, user_id, missions["S-A1-FO-05"], NOW)

    clips = (await client.get("/v1/progress?level=A1", headers=headers)).json()["data"]["level"]["clips"]

    assert clips["first"]["date"] == "2026-11-17"
