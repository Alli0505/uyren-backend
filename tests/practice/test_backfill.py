"""Launch backfill: existing learners' report words join their lists (docs/practice-v1.md)."""

from dataclasses import replace
from datetime import timedelta

from sqlalchemy import select

from app.modules.assessment.pipeline import assess_run, queue_assessment
from app.modules.assessment.stub import StubGrader
from app.modules.practice.backfill import backfill_words
from app.modules.practice.models import LearnerWord
from tests.assessment.helpers import GOOD, finished_run
from tests.practice.helpers import learner_at, seed_words, word_row

WORDS = ["tea", "menu", "bill", "plov", "juice", "salad", "soup", "bread"]


async def test_backfill_spreads_reviews_over_seven_days_and_is_idempotent(app, client, sender, clock):
    user_id, _ = await learner_at(app, client, sender, "A2")
    # Reports graded before the word list existed: grade them, then forget their words.
    for word in WORDS:

        class OneWord:
            async def grade(self, data, word=word):
                return replace(await StubGrader().grade(data), practise_words=[word])

        run_id = await finished_run(app, user_id, GOOD)
        async with app.state.sessionmaker() as session:
            await queue_assessment(session, run_id, now=clock())
            await assess_run(session, run_id, OneWord(), None, app.state.audio_store, now=clock())
        clock.advance(minutes=1)
    await seed_words(app, [word_row(f"w-{w}", w) for w in WORDS])
    launch = clock()

    async with app.state.sessionmaker() as session:
        added = await backfill_words(session, launch)
    async with app.state.sessionmaker() as session:
        again = await backfill_words(session, launch)
        words = (await session.scalars(select(LearnerWord).where(LearnerWord.user_id == user_id))).all()

    assert added == len(WORDS) and again == 0
    assert len(words) == len(WORDS)
    waits = {w.next_review_at - launch for w in words}
    assert min(waits) >= timedelta(days=1) and max(waits) <= timedelta(days=7)
    assert len(waits) == 7  # spread, not all on one day
