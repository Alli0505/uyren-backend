from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update

from app.modules.assessment.models import Assessment
from app.modules.assessment.pipeline import assess_run, queue_assessment
from app.modules.assessment.stub import StubGrader
from app.modules.mission.runs import MissionRun
from tests.assessment.helpers import GOOD, finished_run, signed_in


async def finish_at(app, user_id, when, turns=GOOD, grade=True):
    run_id = await finished_run(app, user_id, turns)
    async with app.state.sessionmaker() as session:
        await session.execute(
            update(MissionRun).where(MissionRun.id == run_id).values(started_at=when, finished_at=when)
        )
        await session.commit()
        if grade:
            await queue_assessment(session, run_id, now=when)
            await assess_run(session, run_id, StubGrader(), None, app.state.audio_store, now=when)
    return run_id


NOW = datetime(2026, 11, 18, 9, 0, tzinfo=UTC)  # the clock fixture's time: 14:00 in Almaty


async def test_history_lists_finished_runs_newest_first_with_paging(app, client, sender):
    user_id, headers = await signed_in(client, sender)
    ids = [await finish_at(app, user_id, NOW - timedelta(days=i)) for i in range(3)]

    first = (await client.get("/v1/runs?limit=2", headers=headers)).json()["data"]
    second = (await client.get(f"/v1/runs?limit=2&before={first['next']}", headers=headers)).json()["data"]

    assert [i["id"] for i in first["items"]] == [str(ids[0]), str(ids[1])]
    assert [i["id"] for i in second["items"]] == [str(ids[2])] and second["next"] is None
    item = first["items"][0]
    assert item["title"] == "At the café" and item["level"] == "A1"
    assert item["report_status"] == "done" and item["total"] is not None and item["band"]


async def test_history_hides_unfinished_runs_and_other_learners(app, client, sender):
    from app.modules.mission.runs import record_start

    user_id, headers = await signed_in(client, sender)
    await finish_at(app, user_id, NOW)
    async with app.state.sessionmaker() as session:
        await record_start(session, user_id, None, "S-A1-PL-01", now=NOW)
    _, stranger = await signed_in(client, sender, phone="+77019998877")

    mine = (await client.get("/v1/runs", headers=headers)).json()["data"]["items"]
    theirs = (await client.get("/v1/runs", headers=stranger)).json()["data"]["items"]

    assert len(mine) == 1 and theirs == []


async def test_turn_audio_is_served_only_to_its_owner(app, client, sender):
    user_id, headers = await signed_in(client, sender)
    run_id = await finish_at(app, user_id, NOW)
    _, stranger = await signed_in(client, sender, phone="+77019998877")

    mine = await client.get(f"/v1/runs/{run_id}/turns/1/audio", headers=headers)
    theirs = await client.get(f"/v1/runs/{run_id}/turns/1/audio", headers=stranger)
    missing = await client.get(f"/v1/runs/{run_id}/turns/9/audio", headers=headers)

    assert mine.status_code == 200 and mine.headers["content-type"] == "audio/wav" and mine.content == b"RIFF"
    assert theirs.status_code == 404 and missing.status_code == 404


async def test_progress_counts_streak_week_minutes_trend_and_areas(app, client, sender):
    user_id, headers = await signed_in(client, sender)
    for days_ago in (0, 1, 2, 5):
        await finish_at(app, user_id, NOW - timedelta(days=days_ago))

    data = (await client.get("/v1/progress?level=A1", headers=headers)).json()["data"]

    assert data["streak"] == {"days": 3, "today_done": True, "best": 3}
    assert [w["missions"] for w in data["week"]] == [0, 1, 0, 0, 1, 1, 1]
    assert data["week"][-1]["date"] == "2026-11-18"
    assert data["totals"] == {"missions": 4, "minutes_spoken": 0}
    assert len(data["trend"]) == 4 and data["trend"][0]["finished_at"] < data["trend"][-1]["finished_at"]
    assert data["areas"]["task"] is not None and data["areas"]["pronunciation"] is None


async def test_minutes_spoken_sum_turn_durations(app, client, sender):
    user_id, headers = await signed_in(client, sender)
    long_turns = [("Hello there my friend", {"en": 1.0}, False, True, 90_000)] * 2
    await finish_at(app, user_id, NOW, turns=long_turns, grade=False)

    data = (await client.get("/v1/progress?level=A1", headers=headers)).json()["data"]

    assert data["totals"]["minutes_spoken"] == 3


async def test_a_new_learner_gets_empty_progress(app, client, sender):
    _, headers = await signed_in(client, sender)

    data = (await client.get("/v1/progress?level=B1", headers=headers)).json()["data"]

    assert data["streak"] == {"days": 0, "today_done": False, "best": 0}
    assert data["totals"] == {"missions": 0, "minutes_spoken": 0}
    assert data["trend"] == [] and data["areas"] == {
        "task": None,
        "fluency": None,
        "language": None,
        "pronunciation": None,
    }
    assert (
        data["level"]["code"] == "B1"
        and data["level"]["completed"] is False
        and data["level"]["clips"] is None
    )


async def _speaking(client, headers):
    return (await client.get("/v1/progress?level=A1", headers=headers)).json()["data"]["skills"]["speaking"]


async def test_speaking_skill_before_any_answer(client, sender):
    _, headers = await signed_in(client, sender)
    assert await _speaking(client, headers) == {"done": 0, "recent_total": None}


async def test_speaking_skill_counts_graded_answers_only(app, client, sender):
    user_id, headers = await signed_in(client, sender)
    for days in (3, 2, 1):
        await finish_at(app, user_id, NOW - timedelta(days=days))
    await finish_at(app, user_id, NOW, grade=False)  # finished, never graded
    data = (await client.get("/v1/progress?level=A1", headers=headers)).json()["data"]
    totals = [point["total"] for point in data["trend"]]
    assert len(totals) == 3
    # The helper answers the same task each time: one distinct task.
    assert data["skills"]["speaking"] == {"done": 1, "recent_total": round(sum(totals) / 3, 2)}


async def test_speaking_skill_averages_the_last_five(app, client, sender):
    user_id, headers = await signed_in(client, sender)
    ids = [await finish_at(app, user_id, NOW - timedelta(days=d)) for d in range(6, 0, -1)]
    async with app.state.sessionmaker() as session:  # the oldest answer scored far lower
        row = await session.scalar(select(Assessment).where(Assessment.run_id == ids[0]))
        row.report = {**row.report, "total": 1.0}
        await session.commit()
    data = (await client.get("/v1/progress?level=A1", headers=headers)).json()["data"]
    newest_five = [point["total"] for point in data["trend"]][-5:]
    assert 1.0 not in newest_five  # the lowered answer is the sixth
    # Exactly the mean of the newest five: including the sixth would pull it down.
    assert data["skills"]["speaking"]["recent_total"] == round(sum(newest_five) / 5, 2)


async def test_speaking_skill_skips_a_report_without_a_total(app, client, sender):
    user_id, headers = await signed_in(client, sender)
    run_id = await finish_at(app, user_id, NOW)
    async with app.state.sessionmaker() as session:
        row = await session.scalar(select(Assessment).where(Assessment.run_id == run_id))
        row.report = {k: v for k, v in row.report.items() if k != "total"}
        await session.commit()
    assert await _speaking(client, headers) == {"done": 1, "recent_total": None}
