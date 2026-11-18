"""Week 6 review: nothing of a deleted learner survives the purge, and nothing new is written after it."""

import uuid
from dataclasses import dataclass, field
from pathlib import Path

import pytest
from sqlalchemy import func, select

from app.modules.account.purge import purge_user
from app.modules.assessment.models import Assessment, Mistake
from app.modules.assessment.pipeline import assess_run, queue_assessment
from app.modules.assessment.stub import StubGrader
from app.modules.identity.models import AuthIdentity, User
from app.modules.mission.catalog import DbRecorder
from app.modules.mission.runs import AccountClosed, MissionRun, MissionTurn, TurnRecord
from app.modules.mission.script import script_from_task
from app.worker import STUCK_QUEUED_AFTER, grade_run, sweep_stuck
from tests.account.test_deletion import bearer, sign_in
from tests.assessment.helpers import GOOD, finished_run
from tests.content.fixtures import task

CAFE = script_from_task(task("S-A1-PL-01", title_en="At the café"), ref="S-A1-PL-01")


@dataclass
class RecordingQueue:
    graded: list = field(default_factory=list)
    purges: list = field(default_factory=list)
    tags: list = field(default_factory=list)
    fail_for: set = field(default_factory=set)

    async def enqueue(self, run_id, retry_tag=None):
        self.graded.append(run_id)

    async def enqueue_purge(self, user_id, retry_tag=None):
        if user_id in self.fail_for:
            raise ConnectionError("redis down")
        self.purges.append(user_id)
        self.tags.append(retry_tag)


def sweep_ctx(app, clock, queue):
    return {"sessionmaker": app.state.sessionmaker, "clock": clock, "queue": queue}


async def deleted_learner(app, client, sender, phone="+77011234567", with_run=True):
    tokens = await sign_in(client, sender, phone)
    user_id = uuid.UUID(tokens["user"]["id"])
    run_id = await finished_run(app, user_id, GOOD) if with_run else None
    requested = await client.post("/v1/me/delete/request", headers=bearer(tokens))
    assert requested.status_code == 200
    confirmed = await client.post(
        "/v1/me/delete/confirm", headers=bearer(tokens), json={"code": sender.last_code(phone)}
    )
    assert confirmed.status_code == 200
    return user_id, run_id


async def count(app, model, *where):
    async with app.state.sessionmaker() as session:
        return await session.scalar(select(func.count()).select_from(model).where(*where))


# 1. The Apple/Google link is personal data too.


async def test_purge_removes_the_apple_or_google_link(app, client, sender):
    user_id, _ = await deleted_learner(app, client, sender, with_run=False)
    async with app.state.sessionmaker() as session:
        session.add(AuthIdentity(user_id=user_id, provider="apple", subject="000123.abc"))
        await session.commit()

    async with app.state.sessionmaker() as session:
        await purge_user(session, user_id, app.state.audio_store, now=app.state.clock())

    assert await count(app, AuthIdentity, AuthIdentity.user_id == user_id) == 0


# 2. Late writes: an open mission socket or a queued grading job must not write after deletion.


async def test_a_deleted_learner_cannot_start_a_run(app, client, sender):
    user_id, _ = await deleted_learner(app, client, sender, with_run=False)
    recorder = DbRecorder(app.state.sessionmaker, app.state.clock, app.state.audio_store)

    with pytest.raises(AccountClosed):
        await recorder.start(user_id, CAFE)

    assert await count(app, MissionRun, MissionRun.user_id == user_id) == 0


async def test_a_deleted_learners_turn_is_not_saved_nor_its_audio(app, client, sender):
    user_id, run_id = await deleted_learner(app, client, sender)
    recorder = DbRecorder(app.state.sessionmaker, app.state.clock, app.state.audio_store)
    audio = Path(app.state.settings.audio_dir) / "runs" / str(run_id) / "turn-09.wav"

    with pytest.raises(AccountClosed):
        await recorder.turn(run_id, TurnRecord(9, "p1", "late turn", {"en": 1.0}, False, True, 900), b"RIFF")

    assert await count(app, MissionTurn, MissionTurn.run_id == run_id, MissionTurn.index == 9) == 0
    assert not audio.exists()


async def test_grading_skips_a_deleted_learners_run(app, client, sender):
    user_id, run_id = await deleted_learner(app, client, sender)
    async with app.state.sessionmaker() as session:
        await queue_assessment(session, run_id, now=app.state.clock())
        with pytest.raises(AccountClosed):
            await assess_run(session, run_id, StubGrader(), None, app.state.audio_store, app.state.clock())
    ctx = {
        "sessionmaker": app.state.sessionmaker,
        "clock": app.state.clock,
        "grader": StubGrader(),
        "scorer": None,
        "audio": app.state.audio_store,
        "job_try": 1,
    }

    assert await grade_run(ctx, str(run_id)) == "skipped"
    assert await count(app, Mistake, Mistake.user_id == user_id) == 0
    assert await count(app, Assessment, Assessment.run_id == run_id, Assessment.report.is_not(None)) == 0


async def test_sweeper_requeues_a_purge_for_a_purged_learner_who_still_owns_runs(app, client, sender, clock):
    user_id, _ = await deleted_learner(app, client, sender, with_run=False)
    async with app.state.sessionmaker() as session:
        await purge_user(session, user_id, app.state.audio_store, now=clock())
    async with app.state.sessionmaker() as session:  # a late write that slipped in after the purge
        session.add(MissionRun(user_id=user_id, tilmate_task_id="S-A1-PL-01", started_at=clock()))
        await session.commit()
    clock.advance(seconds=STUCK_QUEUED_AFTER.total_seconds() + 1)
    queue = RecordingQueue()

    summary = await sweep_stuck(sweep_ctx(app, clock, queue))

    assert queue.purges == [user_id] and summary["purges"] == 1


async def test_sweeper_neither_adopts_nor_regrades_a_deleted_learners_runs(app, client, sender, clock):
    _, run_id = await deleted_learner(app, client, sender)  # finished, never assessed
    clock.advance(seconds=STUCK_QUEUED_AFTER.total_seconds() + 1)
    queue = RecordingQueue()

    summary = await sweep_stuck(sweep_ctx(app, clock, queue))

    assert queue.graded == [] and summary["requeued"] == 0
    assert await count(app, Assessment, Assessment.run_id == run_id) == 0


# 5. The sweeper's purge re-queue: one job per user per 10 minutes, and one failure does not stop the rest.


async def test_purge_requeues_reuse_one_job_id_for_ten_minutes(app, client, sender, clock):
    clock.now = clock.now.replace(minute=0, second=0)
    await deleted_learner(app, client, sender, with_run=False)
    clock.advance(seconds=STUCK_QUEUED_AFTER.total_seconds() + 1)
    queue = RecordingQueue()

    await sweep_stuck(sweep_ctx(app, clock, queue))
    clock.advance(minutes=1)
    await sweep_stuck(sweep_ctx(app, clock, queue))

    assert len(queue.tags) == 2 and queue.tags[0] == queue.tags[1]


async def test_one_failed_purge_enqueue_does_not_stop_the_others(app, client, sender, clock, redis):
    first, _ = await deleted_learner(app, client, sender, phone="+77011234567", with_run=False)
    second, _ = await deleted_learner(app, client, sender, phone="+77011234568", with_run=False)
    clock.advance(seconds=STUCK_QUEUED_AFTER.total_seconds() + 1)
    queue = RecordingQueue(fail_for={first})

    summary = await sweep_stuck(sweep_ctx(app, clock, queue))

    assert queue.purges == [second] and summary["purges"] == 1


# 14. Sweeper and purge edge cases.


async def test_sweeper_skips_recent_and_already_purged_deletions(app, client, sender, clock):
    purged, _ = await deleted_learner(app, client, sender, phone="+77011234567", with_run=False)
    async with app.state.sessionmaker() as session:
        await purge_user(session, purged, app.state.audio_store, now=clock())
    clock.advance(seconds=STUCK_QUEUED_AFTER.total_seconds() + 1)
    await deleted_learner(app, client, sender, phone="+77011234568", with_run=False)  # deleted just now
    queue = RecordingQueue()

    summary = await sweep_stuck(sweep_ctx(app, clock, queue))

    assert queue.purges == [] and summary["purges"] == 0


async def test_purging_an_unknown_user_does_nothing(app):
    async with app.state.sessionmaker() as session:
        await purge_user(session, uuid.uuid4(), app.state.audio_store, now=app.state.clock())

        assert await session.scalar(select(func.count()).select_from(User)) == 0


async def test_purge_twice_keeps_the_first_purge_time(app, client, sender, clock):
    user_id, _ = await deleted_learner(app, client, sender)
    async with app.state.sessionmaker() as session:
        await purge_user(session, user_id, app.state.audio_store, now=clock())
    first = clock()
    clock.advance(hours=1)

    async with app.state.sessionmaker() as session:
        await purge_user(session, user_id, app.state.audio_store, now=clock())
        user = await session.get(User, user_id)

    assert user.purged_at == first and await count(app, MissionRun, MissionRun.user_id == user_id) == 0


async def test_delete_confirm_without_a_request_is_expired(app, client, sender):
    tokens = await sign_in(client, sender)

    response = await client.post("/v1/me/delete/confirm", headers=bearer(tokens), json={"code": "123456"})

    assert response.status_code == 400 and response.json()["error"]["code"] == "otp_expired"


async def test_delete_code_locks_after_too_many_wrong_codes(app, client, sender):
    tokens = await sign_in(client, sender)
    await client.post("/v1/me/delete/request", headers=bearer(tokens))
    right = sender.last_code("+77011234567")
    wrong = "000000" if right != "000000" else "111111"

    codes = []
    for _ in range(app.state.settings.otp_max_attempts):
        response = await client.post("/v1/me/delete/confirm", headers=bearer(tokens), json={"code": wrong})
        codes.append(response.json()["error"]["code"])
    after = await client.post("/v1/me/delete/confirm", headers=bearer(tokens), json={"code": right})

    assert codes[-1] == "otp_locked" and after.json()["error"]["code"] == "otp_expired"
    assert (await client.get("/v1/me", headers=bearer(tokens))).status_code == 200


async def test_asking_for_a_second_delete_code_at_once_is_cooled_down(app, client, sender):
    tokens = await sign_in(client, sender)
    await client.post("/v1/me/delete/request", headers=bearer(tokens))

    again = await client.post("/v1/me/delete/request", headers=bearer(tokens))

    assert again.status_code == 429 and again.json()["error"]["code"] == "otp_cooldown"
    assert again.json()["error"]["retry_after_s"] >= 1


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"code": "123456", "provider": "apple", "id_token": "x" * 40},
        {"provider": "apple"},
        {"id_token": "x" * 40},
        {"code": "12345"},
        {"provider": "facebook", "id_token": "x" * 40},
    ],
    ids=["empty", "both", "provider without token", "token without provider", "short code", "bad provider"],
)
async def test_confirm_body_must_be_one_way_or_the_other(app, client, sender, body):
    tokens = await sign_in(client, sender)

    response = await client.post("/v1/me/delete/confirm", headers=bearer(tokens), json=body)

    assert response.status_code == 422 and response.json()["error"]["code"] == "validation_error"
