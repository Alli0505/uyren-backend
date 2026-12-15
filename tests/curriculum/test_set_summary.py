"""GET /v1/sets/{unit_id}/summary: what the Set complete screen shows (docs/daily-sets-v1.md)."""

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.modules.assessment.models import DONE, Assessment
from app.modules.curriculum.models import Unit
from app.modules.mission.runs import MissionRun
from tests.curriculum.done_helpers import done, done_all, ordered_learner
from tests.curriculum.sets_helpers import seed_sets, set_missions

START = datetime(2026, 11, 18, 8, 0, tzinfo=UTC)


async def summary(client, auth, unit_id):
    return await client.get(f"/v1/sets/{unit_id}/summary", headers=auth)


async def unit_ids(app):
    async with app.state.sessionmaker() as session:
        return list((await session.scalars(select(Unit.id).order_by(Unit.position))).all())


async def grade_speaking(app, user_id, total):
    """A done report for every finished speaking run of the learner, on the 10-point scale."""
    async with app.state.sessionmaker() as session:
        runs = (await session.scalars(select(MissionRun).where(MissionRun.user_id == user_id))).all()
        for run in runs:
            session.add(
                Assessment(
                    id=uuid.uuid4(),
                    run_id=run.id,
                    status=DONE,
                    attempts=1,
                    queued_at=run.finished_at,
                    updated_at=run.finished_at,
                    report={"total": total, "max_total": 10},
                )
            )
        await session.commit()


async def test_summary_of_a_passed_set(app, client, monkeypatch):
    await seed_sets(app, {"A1": 2})
    user_id, auth = await ordered_learner(app, client, monkeypatch)
    first, _ = await set_missions(app)
    for minute, mission in enumerate(first):
        await done(app, user_id, mission, START + timedelta(minutes=minute * 3), total=7.5)  # out of 10
    await grade_speaking(app, user_id, 7.8)
    first_id, second_id = await unit_ids(app)

    response = await summary(client, auth, first_id)

    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["id"] == str(first_id) and data["position"] == 1
    assert data["title"] == "Title L-A1-01" and data["passed"] is True
    assert data["minutes"] == 27
    assert data["listened"] == {"correct": 3, "total": 4}
    assert data["read"] == {"correct": 9, "total": 12}
    assert data["spoke"] == {"mean": 7.8, "max": 10.0}
    # Writing is graded out of 6 (tilmate); the set shows it out of 10, like speaking.
    assert data["wrote"] == {"mean": 7.5, "max": 10.0}
    assert data["next"] == {
        "id": str(second_id),
        "title": "Title L-A1-02",
        "position": 2,
        "lock": None,
        "opens_at": None,
    }


async def test_pending_grades_are_null(app, client, monkeypatch):
    await seed_sets(app, {"A1": 1})
    user_id, auth = await ordered_learner(app, client, monkeypatch)
    (first,) = await set_missions(app)
    await done_all(app, user_id, [m for m in first if m.kind == "task"], START)
    (only,) = await unit_ids(app)

    data = (await summary(client, auth, only)).json()["data"]

    assert data["spoke"]["mean"] is None and data["wrote"]["mean"] is None
    assert data["listened"] == {"correct": 0, "total": 0}
    assert data["passed"] is False and data["next"] is None


async def test_a_long_set_has_no_minutes(app, client, monkeypatch):
    await seed_sets(app, {"A1": 1})
    user_id, auth = await ordered_learner(app, client, monkeypatch)
    (first,) = await set_missions(app)
    await done(app, user_id, first[0], START)
    await done_all(app, user_id, first[1:], START + timedelta(hours=5))
    (only,) = await unit_ids(app)

    assert (await summary(client, auth, only)).json()["data"]["minutes"] is None


async def test_unknown_set_is_404(app, client, monkeypatch):
    await seed_sets(app, {"A1": 1})
    _, auth = await ordered_learner(app, client, monkeypatch)

    response = await summary(client, auth, uuid.uuid4())

    assert response.status_code == 404
