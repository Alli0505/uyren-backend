"""The hourly worker job that sends reminders (docs/reminders-v1.md)."""

import asyncio
from datetime import timedelta

from sqlalchemy import select, update

from app.modules.identity.models import User
from app.modules.progress.days import local_day
from app.modules.reminders import job
from app.modules.reminders.job import SEND_CONCURRENCY, send_reminders
from app.modules.reminders.models import PushDevice, ReminderSent
from app.modules.reminders.push import PushResult
from app.worker import WorkerSettings
from tests.billing.helpers import run_at, seed_tasks
from tests.reminders.helpers import PHONES, RecordingSender, ios_token, job_ctx, learner_with_device
from tests.review.helpers import fresh_headers

NOTHING = {"due": 0, "sent": 0, "failed": 0, "skipped": 0, "errors": 0, "disabled": 0}


def stats(**values) -> dict[str, int]:
    return {**NOTHING, **values}


async def sent_rows(app):
    async with app.state.sessionmaker() as session:
        return (await session.scalars(select(ReminderSent))).all()


async def device(app, token):
    async with app.state.sessionmaker() as session:
        return await session.scalar(select(PushDevice).where(PushDevice.token == token))


async def test_the_reminder_goes_to_every_device_in_its_language(app, client, sender):
    user_id, _ = await learner_with_device(app, client, sender, token=ios_token(), platform="ios", lang="kk")
    body = {"token": "ru-tablet", "platform": "android", "lang": "ru"}
    await client.put("/v1/devices", json=body, headers=fresh_headers(app, user_id))
    ios, android = RecordingSender(), RecordingSender()

    result = await send_reminders(job_ctx(app, ios, android))

    assert result == stats(due=1, sent=1)
    [(token, message)] = ios.sent
    assert token == ios_token() and message.body == "Бүгінгі миссия дайын. Дана сізді күтеді"
    assert message.title == "Uyren" and message.data == {"kind": "daily", "route": "/home/today"}
    [(token, message)] = android.sent
    assert token == "ru-tablet" and message.body == "Миссия дня готова. Дана ждёт вас"
    [row] = await sent_rows(app)
    assert (row.user_id, row.day, row.kind) == (user_id, local_day(app.state.clock()), "daily")
    assert row.sent_at == app.state.clock()


async def test_a_second_run_in_the_same_hour_sends_nothing(app, client, sender):
    await learner_with_device(app, client, sender)
    push = RecordingSender()

    await send_reminders(job_ctx(app, push))
    second = await send_reminders(job_ctx(app, push))

    assert len(push.sent) == 1 and second == NOTHING


async def test_overlapping_runs_send_each_reminder_once(app, client, sender):
    for i, phone in enumerate(PHONES):
        await learner_with_device(app, client, sender, phone, token=f"t{i}")
    push = RecordingSender(delay=0.01)

    first, second = await asyncio.gather(
        send_reminders(job_ctx(app, push)), send_reminders(job_ctx(app, push))
    )

    assert sorted(token for token, _ in push.sent) == ["t0", "t1", "t2"]
    assert first["sent"] + second["sent"] == 3 and len(await sent_rows(app)) == 3


async def test_an_error_after_sending_does_not_send_again_on_the_next_run(app, client, sender, monkeypatch):
    await learner_with_device(app, client, sender)
    push = RecordingSender()

    async def broken(*_args, **_kwargs):
        raise RuntimeError("database went away")

    monkeypatch.setattr(job, "_settle", broken)
    first = await send_reminders(job_ctx(app, push))
    monkeypatch.undo()
    second = await send_reminders(job_ctx(app, push))

    assert first == stats(due=1, errors=1) and second == NOTHING
    assert len(push.sent) == 1 and len(await sent_rows(app)) == 1


async def test_an_invalid_token_is_disabled_and_the_others_still_count(app, client, sender):
    user_id, _ = await learner_with_device(app, client, sender, token="dead")
    body = {"token": "alive", "platform": "android", "lang": "kk"}
    await client.put("/v1/devices", json=body, headers=fresh_headers(app, user_id))
    push = RecordingSender(results={"dead": PushResult.INVALID})

    result = await send_reminders(job_ctx(app, push))

    assert result == stats(due=1, sent=1, disabled=1)
    assert (await device(app, "dead")).disabled_at == app.state.clock()
    assert (await device(app, "alive")).disabled_at is None
    assert len(await sent_rows(app)) == 1


async def test_nothing_is_recorded_when_every_device_failed(app, client, sender):
    await learner_with_device(app, client, sender, token="dead")
    push = RecordingSender(results={"dead": PushResult.INVALID})

    result = await send_reminders(job_ctx(app, push))

    assert result == stats(due=1, failed=1, disabled=1)
    assert await sent_rows(app) == []


async def test_a_sender_error_counts_as_a_failure_and_others_are_still_sent(app, client, sender):
    await learner_with_device(app, client, sender, PHONES[0], token="boom")
    await learner_with_device(app, client, sender, PHONES[1], token="fine")
    push = RecordingSender(explode={"boom"})

    result = await send_reminders(job_ctx(app, push))

    assert result == stats(due=2, sent=1, failed=1)
    assert (await device(app, "boom")).disabled_at is None
    assert len(await sent_rows(app)) == 1


async def test_a_temporary_failure_does_not_disable_the_device(app, client, sender):
    await learner_with_device(app, client, sender, token="busy")
    push = RecordingSender(results={"busy": PushResult.FAILED})

    result = await send_reminders(job_ctx(app, push))

    assert result == stats(due=1, failed=1) and (await device(app, "busy")).disabled_at is None


def after_picking(monkeypatch, action) -> None:
    """Runs `action` between choosing the learners and claiming their reminders."""
    original = job.due_reminders

    async def picked_then(session, now, **kwargs):
        due = await original(session, now, **kwargs)
        if due:
            await action()
        return due

    monkeypatch.setattr(job, "due_reminders", picked_then)


async def test_a_learner_deleted_after_being_picked_gets_nothing(app, client, sender, monkeypatch):
    user_id, _ = await learner_with_device(app, client, sender)

    async def delete() -> None:
        async with app.state.sessionmaker() as session:
            await session.execute(update(User).where(User.id == user_id).values(deleted_at=app.state.clock()))
            await session.commit()

    after_picking(monkeypatch, delete)
    push = RecordingSender()

    result = await send_reminders(job_ctx(app, push))

    assert result == stats(due=1, skipped=1) and push.sent == [] and await sent_rows(app) == []


async def test_a_learner_who_starts_speaking_after_being_picked_gets_nothing(
    app, client, sender, monkeypatch
):
    user_id, _ = await learner_with_device(app, client, sender)
    await seed_tasks(app)

    async def speak() -> None:
        await run_at(app, user_id, app.state.clock() - timedelta(minutes=1))

    after_picking(monkeypatch, speak)
    push = RecordingSender()

    result = await send_reminders(job_ctx(app, push))

    assert result == stats(due=1, skipped=1) and push.sent == []


async def test_hundreds_of_learners_are_each_sent_once_with_bounded_concurrency(app, monkeypatch):
    monkeypatch.setattr(job, "BATCH_SIZE", 64)
    now = app.state.clock()
    users = [User() for _ in range(300)]
    async with app.state.sessionmaker() as session:
        session.add_all(users)
        await session.flush()
        session.add_all(
            PushDevice(
                user_id=u.id,
                token=f"bulk-{i}",
                platform="android",
                lang="kk",
                created_at=now,
                last_seen_at=now,
            )
            for i, u in enumerate(users)
        )
        await session.commit()
    push = RecordingSender(delay=0.02)

    result = await send_reminders(job_ctx(app, push))

    assert result == stats(due=300, sent=300)
    tokens = [token for token, _ in push.sent]
    assert len(tokens) == len(set(tokens)) == 300
    assert 1 < push.max_in_flight <= SEND_CONCURRENCY
    assert len(await sent_rows(app)) == 300


async def test_the_job_runs_at_the_top_of_every_hour_and_may_take_most_of_it():
    [reminders] = [c for c in WorkerSettings.cron_jobs if c.coroutine is send_reminders]

    assert reminders.minute == 0 and reminders.second == 0 and reminders.hour is None
    assert WorkerSettings.job_timeout < reminders.timeout_s < 60 * 60


async def test_each_run_publishes_its_counts_for_the_metrics_endpoint(app, client, sender):
    from app.modules.ops.job_stats import read_reminder_run

    await learner_with_device(app, client, sender)
    ctx = {**job_ctx(app, RecordingSender()), "redis": app.state.redis}

    await send_reminders(ctx)

    published = await read_reminder_run(app.state.redis)
    assert published is not None
    assert published.finished_at == app.state.clock().timestamp()
    assert published.counts == stats(due=1, sent=1)


async def test_a_failure_to_publish_the_counts_does_not_fail_the_run(app, client, sender):
    class BrokenRedis:
        async def hset(self, *_args, **_kwargs):
            raise ConnectionError("redis down")

    await learner_with_device(app, client, sender)
    ctx = {**job_ctx(app, RecordingSender()), "redis": BrokenRedis()}

    assert await send_reminders(ctx) == stats(due=1, sent=1)
