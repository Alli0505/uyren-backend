"""Topic mastery: 8 of the last 10 right over 2+ days; a speaking correction knocks it back."""

import uuid
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta

from app.modules.assessment.pipeline import assess_run, queue_assessment
from app.modules.assessment.report import Correction
from app.modules.assessment.stub import StubGrader
from app.modules.practice.mastery import MASTERY_WINDOW, apply_results
from app.modules.practice.models import TopicProgress
from tests.assessment.helpers import GOOD, finished_run
from tests.practice.helpers import learner_at

NOW = datetime(2026, 12, 1, 9, tzinfo=UTC)
DAY1, DAY2 = date(2026, 12, 1), date(2026, 12, 2)
USER = uuid.uuid4()


def _row(results_by_day):
    row = None
    for day, results in results_by_day:
        row = apply_results(row, USER, "G-A2-07", results, day, NOW)
    return row


def test_eight_of_last_ten_on_two_days_masters():
    row = _row([(DAY1, [True] * 5), (DAY2, [True, True, True, False, False])])

    assert row.state == "mastered" and row.mastered_at == NOW


def test_eight_right_on_one_day_does_not_master():
    row = _row([(DAY1, [True] * 10)])

    assert row.state == "practising" and row.mastered_at is None


def test_only_last_ten_count():
    # The five wrong answers fall out of the window; the ten after them span two days.
    row = _row([(DAY1, [False] * 5 + [True] * 5), (DAY2, [True] * 5)])

    assert len(row.recent) == MASTERY_WINDOW and row.state == "mastered"


def test_seven_of_ten_is_still_practising():
    row = _row([(DAY1, [True] * 4 + [False] * 3), (DAY2, [True] * 3)])

    assert row.state == "practising"


async def test_speaking_correction_knocks_back_a_mastered_topic_and_restarts_it(app, client, sender):
    user_id, _ = await learner_at(app, client, sender, "A2")
    now = app.state.clock()
    async with app.state.sessionmaker() as session:
        session.add(
            TopicProgress(
                user_id=user_id,
                topic_id="G-A1-01",
                state="mastered",
                recent=[{"ok": True, "day": "2026-11-20"}] * 10,
                mastered_at=now,
                updated_at=now,
            )
        )
        await session.commit()

    class TopicGrader:
        async def grade(self, data):
            out = await StubGrader().grade(data)
            fix = Correction(turn=1, original="Hello", better="Hi", topic_id="G-A1-01")
            return replace(out, corrections=[fix])

    run_id = await finished_run(app, user_id, GOOD)
    async with app.state.sessionmaker() as session:
        await queue_assessment(session, run_id, now=now)
        await assess_run(session, run_id, TopicGrader(), None, app.state.audio_store, now=now)

    async with app.state.sessionmaker() as session:
        row = await session.get(TopicProgress, (user_id, "G-A1-01"))
        assert row.state == "practising" and row.recent == [] and row.mastered_at is None
        row = apply_results(row, user_id, "G-A1-01", [True], (now + timedelta(days=1)).date(), now)
        assert row.state == "practising"
