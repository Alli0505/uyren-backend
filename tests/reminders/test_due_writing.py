"""A text sent today is today's mission: no reminder to speak (docs/writing-v1.md)."""

from app.modules.reminders.due import due_reminders
from tests.reminders.helpers import learner_with_device
from tests.writing.helpers import graded_attempt, seed_writing


async def _due(app):
    async with app.state.sessionmaker() as session:
        return await due_reminders(session, app.state.clock())


async def test_writing_today_means_no_reminder(app, client, sender):
    user_id, _ = await learner_with_device(app, client, sender)
    async with app.state.sessionmaker() as session:
        await seed_writing(session, app.state.clock())
    await graded_attempt(app, user_id)
    assert await _due(app) == []


async def test_writing_yesterday_still_gets_todays_reminder(app, client, sender):
    user_id, _ = await learner_with_device(app, client, sender)
    async with app.state.sessionmaker() as session:
        await seed_writing(session, app.state.clock())
    await graded_attempt(app, user_id, days_ago=1)
    [due] = await _due(app)
    assert due.user_id == user_id
