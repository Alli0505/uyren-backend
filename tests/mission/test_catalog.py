import uuid

from sqlalchemy import select

from app.modules.content.models import TilmateTask
from app.modules.content.sync import sync_speaking
from app.modules.curriculum.models import Mission
from app.modules.curriculum.service import create_draft_from_mirror
from app.modules.mission.catalog import DbCatalog, DbRecorder
from app.modules.mission.runs import MissionRun
from tests.content.fixtures import task
from tests.content.test_sync import StubClient


async def seed(app):
    rows = [task(f"S-A1-FO-{i:02d}", theme="Food & drink", type_ord=i) for i in range(1, 6)]
    async with app.state.sessionmaker() as session:
        await sync_speaking(session, StubClient("s1", rows), now=app.state.clock())
        await create_draft_from_mirror(session, label="t", now=app.state.clock())
        return (await session.scalars(select(Mission).order_by(Mission.position))).first()


async def publish_latest(app):
    from app.modules.curriculum.models import CurriculumVersion
    from app.modules.curriculum.service import publish

    async with app.state.sessionmaker() as session:
        latest = (
            await session.scalars(select(CurriculumVersion).order_by(CurriculumVersion.id.desc()))
        ).first()
        await publish(session, latest.id, now=app.state.clock())


async def test_a_curriculum_mission_id_loads_its_task(app):
    mission = await seed(app)
    await publish_latest(app)

    script = await DbCatalog(app.state.sessionmaker).get(str(mission.id))

    assert script.task_id == "S-A1-FO-01"
    assert script.curriculum_mission_id == mission.id and script.ref == str(mission.id)


async def test_a_task_id_loads_free_practice(app):
    await seed(app)

    script = await DbCatalog(app.state.sessionmaker).get("S-A1-FO-03")

    assert script.task_id == "S-A1-FO-03" and script.curriculum_mission_id is None


async def test_unknown_malformed_and_retired_refs_are_none(app):
    await seed(app)
    async with app.state.sessionmaker() as session:
        (await session.get(TilmateTask, "S-A1-FO-02")).retired_at = app.state.clock()
        await session.commit()
    catalog = DbCatalog(app.state.sessionmaker)

    assert await catalog.get(str(uuid.uuid4())) is None
    assert await catalog.get("S-A1-ZZ-99") is None
    assert await catalog.get("not a ref") is None
    assert await catalog.get("S-A1-FO-02") is None


async def test_recorder_writes_start_and_finish(app, client, sender):
    mission = await seed(app)
    phone = "+77011234567"
    await client.post("/v1/auth/otp/request", json={"phone": phone})
    user_id = uuid.UUID(
        (
            await client.post("/v1/auth/otp/verify", json={"phone": phone, "code": sender.last_code(phone)})
        ).json()["data"]["user"]["id"]
    )
    await publish_latest(app)
    script = await DbCatalog(app.state.sessionmaker).get(str(mission.id))
    recorder = DbRecorder(app.state.sessionmaker, app.state.clock, app.state.audio_store)

    run_id = await recorder.start(user_id, script)
    await recorder.finish(run_id, 4, ["p1", "p2", "p3"], 3)

    async with app.state.sessionmaker() as session:
        run = await session.get(MissionRun, run_id)
    assert run.mission_id == mission.id and run.tilmate_task_id == "S-A1-FO-01"
    assert run.finished_at is not None and run.points_covered == ["p1", "p2", "p3"] and run.turns == 4


async def test_missions_of_an_unpublished_version_are_not_startable(app):
    mission = await seed(app)

    assert await DbCatalog(app.state.sessionmaker).get(str(mission.id)) is None


async def test_draft_tasks_are_hidden_when_drafts_are_not_allowed(app):
    await seed(app)
    catalog = DbCatalog(app.state.sessionmaker, allow_draft_tasks=False)

    assert await catalog.get("S-A1-FO-03") is None


async def test_recorder_stores_turn_text_and_audio(app, client, sender):
    from app.modules.mission.runs import MissionTurn, TurnRecord

    mission = await seed(app)
    await publish_latest(app)
    phone = "+77011234567"
    await client.post("/v1/auth/otp/request", json={"phone": phone})
    user_id = uuid.UUID(
        (
            await client.post("/v1/auth/otp/verify", json={"phone": phone, "code": sender.last_code(phone)})
        ).json()["data"]["user"]["id"]
    )
    recorder = DbRecorder(app.state.sessionmaker, app.state.clock, app.state.audio_store)
    run_id = await recorder.start(user_id, await DbCatalog(app.state.sessionmaker).get(str(mission.id)))

    await recorder.turn(
        run_id, TurnRecord(1, "p1", "Hello there friend", {"en": 1.0}, False, True, 1200), b"RIFF-wav"
    )

    async with app.state.sessionmaker() as session:
        turn = (await session.scalars(select(MissionTurn).where(MissionTurn.run_id == run_id))).one()
    assert (turn.index, turn.point_id, turn.covered, turn.duration_ms) == (1, "p1", True, 1200)
    assert await app.state.audio_store.read(turn.audio_key) == b"RIFF-wav"
