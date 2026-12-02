from pathlib import Path

from sqlalchemy import func, select

from app.modules.account.purge import purge_user
from app.modules.assessment.models import Assessment, Mistake
from app.modules.assessment.pipeline import assess_run, queue_assessment
from app.modules.assessment.stub import StubGrader
from app.modules.consent.models import Consent
from app.modules.identity.models import RefreshToken, User
from app.modules.mission.runs import MissionRun, MissionTurn
from tests.assessment.helpers import GOOD, PHONE, finished_run


async def sign_in(client, sender, phone=PHONE):
    await client.post("/v1/auth/otp/request", json={"phone": phone})
    return (
        await client.post("/v1/auth/otp/verify", json={"phone": phone, "code": sender.last_code(phone)})
    ).json()["data"]


def bearer(tokens):
    return {"Authorization": f"Bearer {tokens['access_token']}"}


async def delete_account(client, sender, tokens):
    requested = await client.post("/v1/me/delete/request", headers=bearer(tokens))
    code = sender.last_code(PHONE)
    confirmed = await client.post("/v1/me/delete/confirm", headers=bearer(tokens), json={"code": code})
    return requested, confirmed


async def test_deletion_needs_a_code_sent_to_the_learners_phone(app, client, sender):
    tokens = await sign_in(client, sender)

    requested = await client.post("/v1/me/delete/request", headers=bearer(tokens))

    assert requested.status_code == 200 and requested.json()["data"]["method"] == "code"
    assert sender.sent[-1][0] == PHONE and sender.sent[-1][2].startswith("delete:")


async def test_a_wrong_code_deletes_nothing(app, client, sender):
    tokens = await sign_in(client, sender)
    await client.post("/v1/me/delete/request", headers=bearer(tokens))

    response = await client.post("/v1/me/delete/confirm", headers=bearer(tokens), json={"code": "000000"})

    assert response.json()["error"]["code"] == "otp_invalid"
    assert (await client.get("/v1/me", headers=bearer(tokens))).status_code == 200


async def test_confirmed_deletion_signs_out_everywhere_and_queues_the_erase(app, client, sender):
    tokens = await sign_in(client, sender)
    _, confirmed = await delete_account(client, sender, tokens)

    assert confirmed.json()["data"] == {"status": "deleted"}
    assert (await client.get("/v1/me", headers=bearer(tokens))).status_code == 401
    refresh = await client.post("/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert refresh.status_code == 401
    assert app.state.purge_queue.enqueued == [__import__("uuid").UUID(tokens["user"]["id"])]


async def test_the_number_can_sign_up_again_as_a_new_learner(app, client, sender, redis):
    tokens = await sign_in(client, sender)
    await delete_account(client, sender, tokens)
    for key in await redis.keys("otp:cooldown:*"):
        await redis.delete(key)

    again = await sign_in(client, sender)

    assert again["user"]["is_new"] is True and again["user"]["id"] != tokens["user"]["id"]


async def counts(app, user_id):
    async with app.state.sessionmaker() as session:

        async def n(model, column):
            return await session.scalar(select(func.count()).select_from(model).where(column == user_id))

        runs = await n(MissionRun, MissionRun.user_id)
        turns = await session.scalar(
            select(func.count())
            .select_from(MissionTurn)
            .join(MissionRun)
            .where(MissionRun.user_id == user_id)
        )
        reports = await session.scalar(
            select(func.count()).select_from(Assessment).join(MissionRun).where(MissionRun.user_id == user_id)
        )
        return {
            "runs": runs,
            "turns": turns,
            "reports": reports,
            "mistakes": await n(Mistake, Mistake.user_id),
            "consents": await n(Consent, Consent.user_id),
            "tokens": await n(RefreshToken, RefreshToken.user_id),
        }


async def test_purge_erases_all_learner_data_and_the_phone(app, client, sender):
    import uuid

    tokens = await sign_in(client, sender)
    user_id = uuid.UUID(tokens["user"]["id"])
    version = (await client.get("/v1/consent/current")).json()["data"]["version"]
    await client.post(
        "/v1/consent/accept", headers=bearer(tokens), json={"version": version, "birth_year": 2000}
    )
    run_id = await finished_run(app, user_id, GOOD)
    async with app.state.sessionmaker() as session:
        await queue_assessment(session, run_id, now=app.state.clock())
        await assess_run(session, run_id, StubGrader(), None, app.state.audio_store, now=app.state.clock())
    audio_dir = Path(app.state.settings.audio_dir) / "runs" / str(run_id)
    assert audio_dir.exists()
    await delete_account(client, sender, tokens)

    async with app.state.sessionmaker() as session:
        await purge_user(session, user_id, app.state.audio_store, now=app.state.clock())
        await purge_user(session, user_id, app.state.audio_store, now=app.state.clock())  # safe to repeat
        user = await session.get(User, user_id)

    assert await counts(app, user_id) == {
        "runs": 0,
        "turns": 0,
        "reports": 0,
        "mistakes": 0,
        "consents": 0,
        "tokens": 0,
    }
    assert not audio_dir.exists()
    assert user.phone is None and user.purged_at is not None and user.deleted_at is not None


async def test_purge_refuses_a_live_account(app, client, sender):
    import uuid

    import pytest

    tokens = await sign_in(client, sender)
    async with app.state.sessionmaker() as session:
        with pytest.raises(ValueError, match="not deleted"):
            await purge_user(
                session, uuid.UUID(tokens["user"]["id"]), app.state.audio_store, now=app.state.clock()
            )


async def test_sweeper_requeues_deleted_accounts_that_were_never_purged(app, client, sender, clock):
    import uuid

    from app.worker import STUCK_QUEUED_AFTER, sweep_stuck

    tokens = await sign_in(client, sender)
    app.state.purge_queue.enqueued.clear()
    await delete_account(client, sender, tokens)
    clock.advance(seconds=STUCK_QUEUED_AFTER.total_seconds() + 1)
    purges = []

    class Queue:
        async def enqueue(self, run_id, retry_tag=None):
            pass

        async def enqueue_purge(self, user_id, retry_tag=None):
            purges.append(user_id)

    summary = await sweep_stuck({"sessionmaker": app.state.sessionmaker, "clock": clock, "queue": Queue()})

    assert purges == [uuid.UUID(tokens["user"]["id"])] and summary["purges"] == 1


async def test_purge_erases_practice_rows(app, client, sender):
    import uuid
    from datetime import date

    from app.modules.practice.models import LearnerWord, PracticeAttempt, PracticeSet, TopicProgress

    tokens = await sign_in(client, sender)
    user_id = uuid.UUID(tokens["user"]["id"])
    now = app.state.clock()
    async with app.state.sessionmaker() as session:
        practice_set = PracticeSet(
            user_id=user_id,
            kind="warmup",
            topic_id="G-A1-01",
            item_ids=["x"],
            day=date(2026, 12, 1),
            created_at=now,
        )
        session.add(practice_set)
        await session.flush()
        session.add_all(
            [
                PracticeAttempt(
                    set_id=practice_set.id,
                    user_id=user_id,
                    item_id="x",
                    topic_id="G-A1-01",
                    correct=True,
                    at=now,
                ),
                TopicProgress(
                    user_id=user_id, topic_id="G-A1-01", state="practising", recent=[], updated_at=now
                ),
                LearnerWord(user_id=user_id, word_id="w1", source="report", seen_at=now, next_review_at=now),
            ]
        )
        await session.commit()
    await delete_account(client, sender, tokens)

    async with app.state.sessionmaker() as session:
        await purge_user(session, user_id, app.state.audio_store, now=app.state.clock())

    async with app.state.sessionmaker() as session:
        for model in (PracticeSet, PracticeAttempt, TopicProgress, LearnerWord):
            left = await session.scalar(
                select(func.count()).select_from(model).where(model.user_id == user_id)
            )
            assert left == 0, model.__tablename__


async def test_purge_erases_comprehension_runs(app, client, sender):
    import uuid

    from app.modules.comprehension.models import ComprehensionRun

    tokens = await sign_in(client, sender)
    user_id = uuid.UUID(tokens["user"]["id"])
    now = app.state.clock()
    async with app.state.sessionmaker() as session:
        session.add(
            ComprehensionRun(
                user_id=user_id,
                source="reading",
                item_id="R-A1-01",
                answers={},
                correct=0,
                total=1,
                item_hash="h",
                finished_at=now,
            )
        )
        await session.commit()
    await delete_account(client, sender, tokens)
    async with app.state.sessionmaker() as session:
        await purge_user(session, user_id, app.state.audio_store, now=app.state.clock())
    async with app.state.sessionmaker() as session:
        left = await session.scalar(
            select(func.count()).select_from(ComprehensionRun).where(ComprehensionRun.user_id == user_id)
        )
    assert left == 0
