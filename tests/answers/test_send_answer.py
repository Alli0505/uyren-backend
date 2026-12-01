"""PUT /v1/answers/{id} and GET /v1/missions/{ref} (docs/answers-v1.md)."""

import asyncio
import uuid

from sqlalchemy import func, select

from app.modules.assessment.models import QUEUED, Assessment
from app.modules.mission.runs import MissionRun, MissionTurn
from tests.answers.helpers import OTHER_TASK, TASK, learner, send, wav
from tests.billing.helpers import grant_plus


async def _count(app, model) -> int:
    async with app.state.sessionmaker() as session:
        return await session.scalar(select(func.count()).select_from(model))


async def test_mission_view_has_card_points_and_answer_limits(app, client, sender):
    _, headers = await learner(app, client, sender)

    data = (await client.get(f"/v1/missions/{TASK}", headers=headers)).json()["data"]

    assert data["task_id"] == TASK and data["level"] == "A1"
    assert [p["id"] for p in data["points"]] == ["p1", "p2", "p3"]
    # One recording: tilmate's own instruction, never the socket's "answer Dana" line.
    assert data["instruction_kk"].startswith("Карточканы оқып") and "Дана" not in data["instruction_ru"]
    assert data["timing"] == {"prep_s": 60, "speak_min_s": 45, "speak_max_s": 60}  # the task's own
    assert data["answer"] == {
        "min_s": 3,
        "warn_below_s": 22,
        "max_s": 90,
        "formats": ["audio/mp4", "audio/wav"],
        "sample_rate": 16000,
        "channels": 1,
        "bits": 16,
    }


async def test_placement_and_unknown_missions_are_not_answerable(app, client, sender):
    _, headers = await learner(app, client, sender)

    for ref in ("placement", "S-A1-PL-99", "nonsense"):
        assert (await client.get(f"/v1/missions/{ref}", headers=headers)).status_code == 404
        assert (await send(client, headers, wav(5), mission=ref)).status_code == 404


async def test_sent_answer_becomes_a_finished_counted_run_queued_for_grading(app, client, sender):
    user_id, headers = await learner(app, client, sender)
    answer_id = uuid.uuid4()

    response = await send(client, headers, wav(5), answer_id)

    assert response.status_code == 202
    assert response.json()["data"] == {"run_id": str(answer_id), "status": "queued"}
    async with app.state.sessionmaker() as session:
        run = await session.get(MissionRun, answer_id)
        turn = await session.scalar(select(MissionTurn).where(MissionTurn.run_id == answer_id))
        assessment = await session.scalar(select(Assessment).where(Assessment.run_id == answer_id))
    assert run.user_id == user_id and run.finished_at and run.counted_at and run.turns == 1
    assert run.points_total == 3
    assert turn.needs_transcript and turn.text == "" and turn.duration_ms == 5000
    assert await app.state.audio_store.read(turn.audio_key) == wav(5)
    assert assessment.status == QUEUED
    assert app.state.grading_queue.enqueued == [answer_id]
    report = (await client.get(f"/v1/runs/{answer_id}/report", headers=headers)).json()["data"]
    assert report == {"status": QUEUED, "report": None}


async def test_resending_the_same_answer_is_one_run(app, client, sender):
    _, headers = await learner(app, client, sender)
    answer_id = uuid.uuid4()

    first = await send(client, headers, wav(5), answer_id)
    again = await send(client, headers, wav(5), answer_id)

    assert first.status_code == again.status_code == 202
    assert await _count(app, MissionRun) == 1
    assert app.state.grading_queue.enqueued == [answer_id]


async def test_concurrent_resends_store_one_run(app, client, sender):
    _, headers = await learner(app, client, sender)
    answer_id = uuid.uuid4()

    results = await asyncio.gather(*(send(client, headers, wav(5), answer_id) for _ in range(3)))

    assert {r.status_code for r in results} == {202}
    assert await _count(app, MissionRun) == 1
    async with app.state.sessionmaker() as session:
        key = await session.scalar(select(MissionTurn.audio_key))
    assert await app.state.audio_store.read(key) == wav(5)


async def test_an_answer_id_of_another_learner_or_mission_conflicts(app, client, sender):
    _, headers = await learner(app, client, sender)
    _, other = await learner(app, client, sender, phone="+77017654321")
    answer_id = uuid.uuid4()
    await send(client, headers, wav(5), answer_id)

    assert (await send(client, other, wav(5), answer_id)).json()["error"]["code"] == "answer_conflict"
    taken = await send(client, headers, wav(5), answer_id, mission=OTHER_TASK)
    assert taken.status_code == 409


async def test_free_learner_gets_one_mission_a_day_plus_gets_more(app, client, sender):
    user_id, headers = await learner(app, client, sender)

    assert (await send(client, headers, wav(5))).status_code == 202
    refused = await send(client, headers, wav(5), mission=OTHER_TASK)
    assert refused.status_code == 402 and refused.json()["error"]["code"] == "quota_exceeded"
    assert await _count(app, MissionRun) == 1
    assert len(list((app.state.audio_store._root / "runs").iterdir())) == 1  # the refused file is gone

    await grant_plus(app, user_id, app.state.clock())
    assert (await send(client, headers, wav(5), mission=OTHER_TASK)).status_code == 202


async def test_two_sends_at_once_never_both_use_the_free_mission(app, client, sender):
    _, headers = await learner(app, client, sender)

    results = await asyncio.gather(
        send(client, headers, wav(5)), send(client, headers, wav(5), mission=OTHER_TASK)
    )

    assert sorted(r.status_code for r in results) == [202, 402]


async def test_needs_granted_consent(app, client, sender):
    _, headers = await learner(app, client, sender, consent=False)

    response = await send(client, headers, wav(5))

    assert response.status_code == 403 and response.json()["error"]["code"] == "consent_required"


async def test_rejects_wrong_format_too_short_and_too_long(app, client, sender):
    _, headers = await learner(app, client, sender)

    cases = {
        b"not a wav at all": (415, "answer_format"),
        wav(5, rate=44_100): (415, "answer_format"),
        wav(5, channels=2): (415, "answer_format"),
        wav(2.5): (422, "answer_too_short"),
        wav(91.1): (422, "answer_too_long"),
        wav(92): (413, "answer_too_large"),
    }
    for body, (status, code) in cases.items():
        response = await send(client, headers, body)
        assert (response.status_code, response.json()["error"]["code"]) == (status, code)
    assert await _count(app, MissionRun) == 0


async def test_daily_audio_budget_is_shared_and_charged(app, client, sender, settings):
    user_id, headers = await learner(app, client, sender)
    guards = app.state.mission_guards
    await guards.add_audio(user_id, settings.daily_audio_minutes * 60 - 4)

    refused = await send(client, headers, wav(5))
    assert refused.status_code == 429 and refused.json()["error"]["code"] == "daily_audio_limit"

    await guards.add_audio(user_id, -10)
    assert (await send(client, headers, wav(5))).status_code == 202
    assert await guards.audio_left_s(user_id) == 9  # 4 left + 10 back - 5 spoken


async def test_sends_are_rate_limited_per_learner(app, client, sender, settings):
    _, headers = await learner(app, client, sender)
    for _ in range(settings.answers_per_user_per_hour):
        await send(client, headers, b"x")

    assert (await send(client, headers, wav(5))).status_code == 429


async def test_a_recording_stopped_a_moment_after_the_auto_stop_is_accepted(app, client, sender):
    _, headers = await learner(app, client, sender)  # the task's auto-stop is 60 + 30 s

    assert (await send(client, headers, wav(90.6))).status_code == 202
