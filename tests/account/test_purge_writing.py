"""Deleting an account erases the learner's texts (docs/writing-v1.md)."""

from sqlalchemy import func, select, update

from app.modules.account.purge import purge_user
from app.modules.identity.models import User
from app.modules.writing.models import WritingAttempt
from tests.practice.helpers import learner_at
from tests.writing.helpers import graded_attempt, new_attempt, seed_writing


async def test_purge_erases_writing_attempts(app, client, sender):
    async with app.state.sessionmaker() as session:
        await seed_writing(session, app.state.clock())
    user_id, _ = await learner_at(app, client, sender, "A1")
    other, _ = await learner_at(app, client, sender, "A1", phone="+77015550177")
    await graded_attempt(app, user_id)
    await graded_attempt(app, other)
    async with app.state.sessionmaker() as session:
        session.add(new_attempt(user_id))  # still queued
        await session.execute(update(User).where(User.id == user_id).values(deleted_at=app.state.clock()))
        await session.commit()
        await purge_user(session, user_id, app.state.audio_store, now=app.state.clock())
        count = select(func.count()).select_from(WritingAttempt)
        assert await session.scalar(count.where(WritingAttempt.user_id == user_id)) == 0
        assert await session.scalar(count.where(WritingAttempt.user_id == other)) == 1
