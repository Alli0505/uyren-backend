"""Account deletion erases devices, reminder settings and the sent log (docs/reminders-v1.md)."""

from sqlalchemy import func, select, update

from app.modules.account.purge import purge_user
from app.modules.identity.models import User
from app.modules.reminders.job import send_reminders
from app.modules.reminders.models import PushDevice, ReminderSent, ReminderSetting
from tests.reminders.helpers import PHONES, RecordingSender, job_ctx, learner_with_device


async def rows(app, user_id) -> dict[str, int]:
    async with app.state.sessionmaker() as session:

        async def n(model):
            return await session.scalar(
                select(func.count()).select_from(model).where(model.user_id == user_id)
            )

        return {
            "devices": await n(PushDevice),
            "settings": await n(ReminderSetting),
            "sent": await n(ReminderSent),
        }


async def test_purge_erases_the_three_reminder_tables(app, client, sender):
    user_id, headers = await learner_with_device(app, client, sender)
    other, _ = await learner_with_device(app, client, sender, PHONES[1], token="other")
    await client.put("/v1/reminders", json={"enabled": True, "hour": 19}, headers=headers)
    await send_reminders(job_ctx(app, RecordingSender()))
    assert await rows(app, user_id) == {"devices": 1, "settings": 1, "sent": 1}

    async with app.state.sessionmaker() as session:
        await session.execute(update(User).where(User.id == user_id).values(deleted_at=app.state.clock()))
        await session.commit()
        await purge_user(session, user_id, app.state.audio_store, now=app.state.clock())

    assert await rows(app, user_id) == {"devices": 0, "settings": 0, "sent": 0}
    assert await rows(app, other) == {"devices": 1, "settings": 0, "sent": 1}
