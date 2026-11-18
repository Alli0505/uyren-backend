"""Regression tests from the progress review."""

import uuid
from datetime import timedelta

from sqlalchemy import update

from app.modules.mission.runs import MissionTurn, record_start
from tests.assessment.helpers import signed_in
from tests.progress.test_progress_api import NOW, finish_at


async def test_out_of_range_turn_index_is_not_found_not_a_crash(app, client, sender):
    user_id, headers = await signed_in(client, sender)
    run_id = await finish_at(app, user_id, NOW, grade=False)

    response = await client.get(f"/v1/runs/{run_id}/turns/99999/audio", headers=headers)

    assert response.status_code in (404, 422)
    assert response.json()["error"]["code"] in ("not_found", "validation_error")


async def test_a_turn_without_audio_is_not_found(app, client, sender):
    user_id, headers = await signed_in(client, sender)
    run_id = await finish_at(app, user_id, NOW, grade=False)
    async with app.state.sessionmaker() as session:
        await session.execute(update(MissionTurn).where(MissionTurn.run_id == run_id).values(audio_key=None))
        await session.commit()

    assert (await client.get(f"/v1/runs/{run_id}/turns/1/audio", headers=headers)).status_code == 404


async def test_audio_is_marked_nosniff(app, client, sender):
    user_id, headers = await signed_in(client, sender)
    run_id = await finish_at(app, user_id, NOW, grade=False)

    response = await client.get(f"/v1/runs/{run_id}/turns/1/audio", headers=headers)

    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["content-length"] == "4"


async def test_unusable_paging_cursors_are_rejected(app, client, sender):
    user_id, headers = await signed_in(client, sender)
    await finish_at(app, user_id, NOW)
    other_id, _ = await signed_in(client, sender, phone="+77019998877")
    foreign = await finish_at(app, other_id, NOW)
    async with app.state.sessionmaker() as session:
        unfinished = await record_start(session, user_id, None, "S-A1-PL-01", now=NOW)

    for cursor in (uuid.uuid4(), foreign, unfinished):
        response = await client.get(f"/v1/runs?before={cursor}", headers=headers)
        assert response.status_code == 422
        assert response.json()["error"]["code"] == "invalid_cursor"


async def test_paging_keeps_runs_that_share_a_finish_time(app, client, sender):
    user_id, headers = await signed_in(client, sender)
    ids = {await finish_at(app, user_id, NOW, grade=False) for _ in range(3)}

    seen, cursor = [], None
    while True:
        url = "/v1/runs?limit=1" + (f"&before={cursor}" if cursor else "")
        page = (await client.get(url, headers=headers)).json()["data"]
        seen += [item["id"] for item in page["items"]]
        cursor = page["next"]
        if cursor is None:
            break

    assert sorted(seen) == sorted(map(str, ids)) and len(seen) == 3


async def test_a_run_finished_at_local_midnight_counts_for_the_new_day(app, client, sender):
    user_id, headers = await signed_in(client, sender)
    local_midnight = NOW.replace(hour=19, minute=0) - timedelta(days=1)  # 2026-11-18 00:00 in Almaty
    await finish_at(app, user_id, local_midnight, grade=False)

    week = (await client.get("/v1/progress?level=A1", headers=headers)).json()["data"]["week"]

    assert week[-1] == {"date": "2026-11-18", "missions": 1}


async def test_odd_language_tags_do_not_break_progress(app, client, sender):
    user_id, headers = await signed_in(client, sender)
    run_id = await finish_at(app, user_id, NOW, grade=False)
    async with app.state.sessionmaker() as session:
        await session.execute(
            update(MissionTurn).where(MissionTurn.run_id == run_id).values(languages={"en": "x"})
        )
        await session.commit()

    assert (await client.get("/v1/progress?level=A1", headers=headers)).status_code == 200
