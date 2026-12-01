"""The practice tables (docs/practice-v1.md) store and read back what the module needs."""

import uuid
from datetime import date

from sqlalchemy import select

from app.modules.practice.models import LearnerWord, PracticeAttempt, PracticeSet, TopicProgress
from tests.answers.helpers import learner


async def test_practice_tables_round_trip(app, client, sender):
    user_id, _ = await learner(app, client, sender)
    now = app.state.clock()
    async with app.state.sessionmaker() as session:
        practice_set = PracticeSet(
            user_id=user_id,
            kind="warmup",
            topic_id="G-A2-07",
            item_ids=["G-A2-07-e2r-0046", "G-A2-07-e2r-0047"],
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
                    item_id="G-A2-07-e2r-0046",
                    topic_id="G-A2-07",
                    correct=True,
                    at=now,
                ),
                TopicProgress(
                    user_id=user_id,
                    topic_id="G-A2-07",
                    state="practising",
                    recent=[{"ok": True, "day": "2026-12-01"}],
                    updated_at=now,
                ),
                LearnerWord(
                    user_id=user_id, word_id="22105-1", source="report", seen_at=now, next_review_at=now
                ),
            ]
        )
        await session.commit()

    async with app.state.sessionmaker() as session:
        stored = await session.scalar(select(PracticeSet).where(PracticeSet.user_id == user_id))
        assert stored is not None and stored.item_ids == ["G-A2-07-e2r-0046", "G-A2-07-e2r-0047"]
        assert stored.posted_at is None and stored.summary is None
        progress = await session.get(TopicProgress, (user_id, "G-A2-07"))
        assert progress is not None and progress.recent == [{"ok": True, "day": "2026-12-01"}]
        word = await session.scalar(select(LearnerWord).where(LearnerWord.user_id == user_id))
        assert (
            word is not None and word.step == 0 and word.known_at is None and isinstance(word.id, uuid.UUID)
        )
