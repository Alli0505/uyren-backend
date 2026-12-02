"""Reading keeps the streak, but the reminder still asks to speak (docs/listening-reading-v1.md)."""

from app.modules.reminders.due import due_reminders
from tests.comprehension.test_progress import _run
from tests.reminders.helpers import learner_with_device


async def _due(app):
    async with app.state.sessionmaker() as session:
        return await due_reminders(session, app.state.clock())


async def test_reading_today_still_gets_the_speak_reminder(app, client, sender):
    user_id, _ = await learner_with_device(app, client, sender)
    for days_ago in (0, 1, 2, 3):
        await _run(app, user_id, days_ago=days_ago, item_id=f"R-A1-0{days_ago}")
    [due] = await _due(app)
    # Today is done for the streak, but nothing was spoken: the daily nudge to speak still goes.
    assert (due.user_id, due.kind) == (user_id, "daily")


async def test_a_reading_streak_is_protected_by_the_streak_reminder(app, client, sender):
    user_id, _ = await learner_with_device(app, client, sender)
    for days_ago in (1, 2, 3):
        await _run(app, user_id, days_ago=days_ago, item_id=f"R-A1-0{days_ago}")
    [due] = await _due(app)
    assert (due.kind, due.count) == ("streak", 3)
