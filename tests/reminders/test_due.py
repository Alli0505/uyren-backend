"""Who gets a reminder this hour, and which one (docs/reminders-v1.md)."""

from datetime import timedelta

import pytest
from sqlalchemy import update

from app.modules.identity.models import User
from app.modules.mission.script import PLACEMENT_TASK_ID
from app.modules.reminders.due import due_reminders, message_for
from app.modules.reminders.models import PushDevice, ReminderSent
from app.modules.reminders.push import PushMessage
from tests.billing.helpers import run_at, seed_tasks
from tests.reminders.helpers import PHONES, learner_with_device
from tests.review.helpers import add_mistakes, fresh_headers


async def due_now(app):
    async with app.state.sessionmaker() as session:
        return await due_reminders(session, app.state.clock())


async def test_a_learner_with_a_device_gets_the_daily_reminder_at_19_almaty(app, client, sender):
    user_id, _ = await learner_with_device(app, client, sender, token="tok", lang="ru")

    [due] = await due_now(app)

    assert (due.user_id, due.kind, due.count) == (user_id, "daily", 0)
    assert [(d.token, d.platform, d.lang) for d in due.devices] == [("tok", "android", "ru")]


async def test_nobody_is_due_outside_their_hour(app, client, sender):
    await learner_with_device(app, client, sender)
    app.state.clock.advance(hours=-1)

    assert await due_now(app) == []


async def test_the_chosen_hour_is_used(app, client, sender):
    user_id, headers = await learner_with_device(app, client, sender)
    await client.put("/v1/reminders", json={"enabled": True, "hour": 9}, headers=headers)

    assert await due_now(app) == []
    app.state.clock.advance(hours=-10)  # 04:00 UTC = 09:00 Almaty
    assert [d.user_id for d in await due_now(app)] == [user_id]


async def test_disabled_reminders_are_not_sent(app, client, sender):
    _, headers = await learner_with_device(app, client, sender)
    await client.put("/v1/reminders", json={"enabled": False, "hour": 19}, headers=headers)

    assert await due_now(app) == []


async def test_learners_without_an_active_device_are_skipped(app, client, sender):
    from tests.assessment.helpers import signed_in

    await signed_in(client, sender, PHONES[1])
    await learner_with_device(app, client, sender)
    async with app.state.sessionmaker() as session:
        await session.execute(update(PushDevice).values(disabled_at=app.state.clock()))
        await session.commit()

    assert await due_now(app) == []


async def test_only_active_devices_are_listed(app, client, sender):
    user_id, _ = await learner_with_device(app, client, sender, token="a")
    body = {"token": "b", "platform": "android", "lang": "kk"}
    await client.put("/v1/devices", json=body, headers=fresh_headers(app, user_id))
    async with app.state.sessionmaker() as session:
        await session.execute(
            update(PushDevice).where(PushDevice.token == "a").values(disabled_at=app.state.clock())
        )
        await session.commit()

    [due] = await due_now(app)

    assert [d.token for d in due.devices] == ["b"]


async def test_deleted_accounts_are_skipped(app, client, sender):
    user_id, _ = await learner_with_device(app, client, sender)
    async with app.state.sessionmaker() as session:
        await session.execute(update(User).where(User.id == user_id).values(deleted_at=app.state.clock()))
        await session.commit()

    assert await due_now(app) == []


async def test_one_reminder_a_day(app, client, sender):
    user_id, _ = await learner_with_device(app, client, sender)
    now = app.state.clock()
    async with app.state.sessionmaker() as session:
        session.add(
            ReminderSent(user_id=user_id, day=(now - timedelta(days=1)).date(), kind="daily", sent_at=now)
        )
        await session.commit()
    assert len(await due_now(app)) == 1  # yesterday's does not count

    async with app.state.sessionmaker() as session:
        session.add(ReminderSent(user_id=user_id, day=now.date(), kind="daily", sent_at=now))
        await session.commit()
    assert await due_now(app) == []


async def test_a_learner_who_spoke_today_is_not_reminded(app, client, sender):
    user_id, _ = await learner_with_device(app, client, sender)
    await seed_tasks(app)
    await run_at(app, user_id, app.state.clock() - timedelta(hours=10))  # 09:00 Almaty, not finished

    assert await due_now(app) == []


async def test_a_level_check_today_counts_as_speaking(app, client, sender):
    user_id, _ = await learner_with_device(app, client, sender)
    await run_at(app, user_id, app.state.clock() - timedelta(hours=1), task_id=PLACEMENT_TASK_ID)

    assert await due_now(app) == []


async def test_speaking_before_almaty_midnight_was_yesterday(app, client, sender):
    user_id, _ = await learner_with_device(app, client, sender)
    await seed_tasks(app)
    # 18:30 UTC the day before is 23:30 in Almaty: yesterday.
    await run_at(app, user_id, app.state.clock() - timedelta(hours=19, minutes=30))

    [due] = await due_now(app)
    assert due.kind == "daily"


async def test_a_run_never_spoken_does_not_count(app, client, sender):
    user_id, _ = await learner_with_device(app, client, sender)
    await seed_tasks(app)
    await run_at(app, user_id, app.state.clock() - timedelta(hours=1), spoke=False)

    assert len(await due_now(app)) == 1


async def test_due_fixes_ask_for_the_warmup(app, client, sender):
    user_id, _ = await learner_with_device(app, client, sender)
    await seed_tasks(app)
    run_id = await run_at(app, user_id, app.state.clock() - timedelta(days=3), finished=True)
    await add_mistakes(app, user_id, run_id, [-1, -0.5, 2])

    [due] = await due_now(app)

    assert (due.kind, due.count) == ("warmup", 2)


async def test_a_streak_that_would_break_today(app, client, sender):
    user_id, _ = await learner_with_device(app, client, sender)
    await seed_tasks(app)
    for days in (1, 2, 3):
        await run_at(app, user_id, app.state.clock() - timedelta(days=days), finished=True)

    [due] = await due_now(app)

    assert (due.kind, due.count) == ("streak", 3)


async def test_a_one_day_streak_gets_the_daily_reminder(app, client, sender):
    user_id, _ = await learner_with_device(app, client, sender)
    await seed_tasks(app)
    await run_at(app, user_id, app.state.clock() - timedelta(days=1), finished=True)
    await run_at(app, user_id, app.state.clock() - timedelta(days=3), finished=True)

    [due] = await due_now(app)

    assert due.kind == "daily"


async def test_level_checks_do_not_make_a_streak(app, client, sender):
    user_id, _ = await learner_with_device(app, client, sender)
    for days in (1, 2):
        await run_at(app, user_id, app.state.clock() - timedelta(days=days), PLACEMENT_TASK_ID, finished=True)

    [due] = await due_now(app)

    assert due.kind == "daily"


async def test_the_warmup_comes_before_the_streak(app, client, sender):
    user_id, _ = await learner_with_device(app, client, sender)
    await seed_tasks(app)
    run_id = None
    for days in (1, 2):
        run_id = await run_at(app, user_id, app.state.clock() - timedelta(days=days), finished=True)
    await add_mistakes(app, user_id, run_id, [-1])

    [due] = await due_now(app)

    assert (due.kind, due.count) == ("warmup", 1)


async def test_learners_are_picked_independently(app, client, sender):
    first, _ = await learner_with_device(app, client, sender, PHONES[0], token="a")
    second, _ = await learner_with_device(app, client, sender, PHONES[1], token="b")
    await seed_tasks(app)
    await run_at(app, first, app.state.clock() - timedelta(hours=1))

    assert [d.user_id for d in await due_now(app)] == [second]


@pytest.mark.parametrize(
    ("kind", "count", "lang", "body", "route"),
    [
        ("warmup", 3, "kk", "Қайта айт: 3 түзету сізді күтіп тұр", "/warmup"),
        ("warmup", 3, "ru", "Повтори: вас ждут исправления (3)", "/warmup"),
        ("streak", 4, "kk", "4 күн қатарынан! Бүгін де Данамен сөйлесіңіз", "/home/today"),
        ("streak", 4, "ru", "Серия 4 дн. подряд — поговорите с Даной и сегодня", "/home/today"),
        ("daily", 0, "kk", "Бүгінгі миссия дайын. Дана сізді күтеді", "/home/today"),
        ("daily", 0, "ru", "Миссия дня готова. Дана ждёт вас", "/home/today"),
    ],
)
def test_messages(kind, count, lang, body, route):
    assert message_for(kind, count, lang) == PushMessage(
        title="Uyren", body=body, data={"kind": kind, "route": route}
    )


async def test_learners_come_in_pages_by_id(app, client, sender):
    ids = []
    for i, phone in enumerate(PHONES):
        user_id, _ = await learner_with_device(app, client, sender, phone, token=f"t{i}")
        ids.append(user_id)

    async with app.state.sessionmaker() as session:
        first = await due_reminders(session, app.state.clock(), limit=2)
        rest = await due_reminders(session, app.state.clock(), after=first[-1].user_id, limit=2)

    assert [d.user_id for d in first + rest] == sorted(ids)
    assert len(first) == 2 and len(rest) == 1


async def test_a_streak_longer_than_the_lookback_is_counted_in_full(app, client, sender, monkeypatch):
    from app.modules.reminders import due as due_module

    monkeypatch.setattr(due_module, "STREAK_LOOKBACK_DAYS", 3)
    user_id, _ = await learner_with_device(app, client, sender)
    await seed_tasks(app)
    for days in range(1, 7):
        await run_at(app, user_id, app.state.clock() - timedelta(days=days), finished=True)

    [due] = await due_now(app)

    assert (due.kind, due.count) == ("streak", 6)


async def test_fixes_and_streaks_are_read_per_learner_in_bulk(app, client, sender):
    first, _ = await learner_with_device(app, client, sender, PHONES[0], token="a")
    second, _ = await learner_with_device(app, client, sender, PHONES[1], token="b")
    third, _ = await learner_with_device(app, client, sender, PHONES[2], token="c")
    await seed_tasks(app)
    run_id = await run_at(app, first, app.state.clock() - timedelta(days=4), finished=True)
    await add_mistakes(app, first, run_id, [-1, -1])
    for days in (1, 2):
        await run_at(app, second, app.state.clock() - timedelta(days=days), finished=True)

    kinds = {d.user_id: (d.kind, d.count) for d in await due_now(app)}

    assert kinds == {first: ("warmup", 2), second: ("streak", 2), third: ("daily", 0)}
