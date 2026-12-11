import uuid
from datetime import timedelta

import pytest
from sqlalchemy import update

from app.modules.identity.models import User
from app.modules.practice.models import TopicProgress
from app.modules.writing.models import FAILED, GRADED, GRADING, OFF_TOPIC, QUEUED, WritingAttempt
from app.modules.writing.pipeline import grade_attempt, mark_failed, stuck_attempts
from app.modules.writing.ports import WritingGradingFailed
from app.modules.writing.quota import claim_attempt
from app.modules.writing.scoring import GraderResult
from app.modules.writing.stub import StubWritingGrader
from tests.billing.helpers import grant_plus
from tests.practice.helpers import learner_at, seed_topic
from tests.writing.helpers import new_attempt, seed_writing

TEXT = "Hi Dias,\nI am so sorry, I am late. My bus is very slow today. I can come at six.\nAsel"


class FakeGrader:
    name = "fake-writing"

    def __init__(self, **over) -> None:
        self.over = over

    async def grade(self, data):
        fields = {
            "off_topic": False,
            "unsafe": False,
            "points_covered": [True, True, True],
            "d_scores": {},
            "sentences": [{}],
            "corrections": [],
        }
        return GraderResult(**{**fields, **self.over})


@pytest.fixture
async def learner(app, client):
    async with app.state.sessionmaker() as session:
        await seed_writing(session, app.state.clock())
    user_id, _ = await learner_at(app, client, "A1")
    await grant_plus(app, user_id, app.state.clock())  # off the path: Plus may write (docs/daily-sets-v1.md)
    return user_id


async def _queued(app, user_id, text=TEXT) -> uuid.UUID:
    attempt = new_attempt(user_id, text=text)
    async with app.state.sessionmaker() as session:
        await claim_attempt(session, attempt, app.state.clock())
    return attempt.id


async def _get(app, attempt_id) -> WritingAttempt:
    async with app.state.sessionmaker() as session:
        attempt = await session.get(WritingAttempt, attempt_id)
        assert attempt is not None
        return attempt


async def _grade(app, attempt_id, grader=None) -> str:
    async with app.state.sessionmaker() as session:
        return await grade_attempt(session, attempt_id, grader or StubWritingGrader(), app.state.clock())


async def test_queued_attempt_is_graded_into_a_report(app, learner):
    attempt_id = await _queued(app, learner)
    assert await _grade(app, attempt_id) == GRADED
    attempt = await _get(app, attempt_id)
    assert attempt.status == GRADED and attempt.grader == "stub-writing-v1" and attempt.tries == 1
    assert attempt.report is not None and attempt.report["max_total"] == 10
    assert attempt.total == attempt.report["total"] and attempt.band == attempt.report["band"]
    assert attempt.graded_at is not None


async def test_graded_attempt_is_not_graded_again(app, learner):
    attempt_id = await _queued(app, learner)
    await _grade(app, attempt_id)
    assert await _grade(app, attempt_id) == "skipped"


async def test_off_topic_keeps_the_attempt_counted(app, learner):
    attempt_id = await _queued(app, learner)
    assert await _grade(app, attempt_id, FakeGrader(off_topic=True)) == OFF_TOPIC
    attempt = await _get(app, attempt_id)
    assert attempt.counted_at is not None and attempt.total is None
    assert attempt.report == {"status": OFF_TOPIC, "task_id": "W-A1-01"}


async def test_failed_attempt_is_no_longer_counted(app, learner):
    attempt_id = await _queued(app, learner)
    async with app.state.sessionmaker() as session:
        await mark_failed(session, attempt_id, app.state.clock())
    attempt = await _get(app, attempt_id)
    assert attempt.status == FAILED and attempt.counted_at is None
    await _queued(app, learner)  # the day's mission is free again


async def test_deleted_learners_attempt_is_skipped(app, learner):
    attempt_id = await _queued(app, learner)
    async with app.state.sessionmaker() as session:
        await session.execute(update(User).where(User.id == learner).values(deleted_at=app.state.clock()))
        await session.commit()
    assert await _grade(app, attempt_id) == "skipped"
    assert (await _get(app, attempt_id)).status == QUEUED


async def test_corrections_with_topics_knock_back_mastery(app, learner):
    await seed_topic(app, "G-A1-03", "A1")
    now = app.state.clock()
    async with app.state.sessionmaker() as session:
        session.add(
            TopicProgress(user_id=learner, topic_id="G-A1-03", state="mastered", recent=[], updated_at=now)
        )
        await session.commit()
    correction = {
        "original": "I am late",
        "suggestion": "I'm running late",
        "type": "grammar",
        "sub": "G2",
        "severity": "minor",
        "explanation": "x",
        "topic_id": "G-A1-03",
    }
    attempt_id = await _queued(app, learner)
    await _grade(app, attempt_id, FakeGrader(corrections=[correction]))
    async with app.state.sessionmaker() as session:
        row = await session.get(TopicProgress, (learner, "G-A1-03"))
        assert row is not None and row.state == "practising"


async def test_sweeper_finds_stuck_attempts(app, learner):
    queued_id = await _queued(app, learner)
    async with app.state.sessionmaker() as session:
        later = app.state.clock() + timedelta(minutes=3)
        assert [a.id for a in await stuck_attempts(session, later, 10)] == [queued_id]
        assert await stuck_attempts(session, app.state.clock(), 10) == []
        await session.execute(
            update(WritingAttempt)
            .where(WritingAttempt.id == queued_id)
            .values(status=GRADING, updated_at=later)
        )
        await session.commit()
        assert await stuck_attempts(session, later + timedelta(minutes=3), 10) == []
        assert [a.id for a in await stuck_attempts(session, later + timedelta(minutes=12), 10)] == [queued_id]


async def test_an_attempt_another_job_is_grading_is_skipped(app, learner):
    attempt_id = await _queued(app, learner)
    async with app.state.sessionmaker() as session:
        await session.execute(
            update(WritingAttempt)
            .where(WritingAttempt.id == attempt_id)
            .values(status=GRADING, updated_at=app.state.clock())
        )
        await session.commit()
    assert await _grade(app, attempt_id) == "skipped"


async def test_the_model_cannot_shrink_the_task_points(app, learner):
    attempt_id = await _queued(app, learner)
    await _grade(app, attempt_id, FakeGrader(points_covered=[True, True]))  # the task has 3 points
    c1 = (await _get(app, attempt_id)).report["criteria"]["content"][0]
    assert c1["score"] == 0.33 and c1["why"] == ["Раскрыто пунктов задания: 2 из 3."]


async def test_no_sentence_judgements_for_a_real_text_is_a_retry(app, learner):
    attempt_id = await _queued(app, learner)
    with pytest.raises(WritingGradingFailed):
        await _grade(app, attempt_id, FakeGrader(sentences=[]))


class DeletingGrader(FakeGrader):
    """The learner deletes their account while the model is thinking."""

    def __init__(self, app, user_id, correction) -> None:
        super().__init__(corrections=[correction])
        self.app, self.user_id = app, user_id

    async def grade(self, data):
        async with self.app.state.sessionmaker() as session:
            await session.execute(
                update(User).where(User.id == self.user_id).values(deleted_at=self.app.state.clock())
            )
            await session.commit()
        return await super().grade(data)


async def test_nothing_is_written_for_a_learner_who_left_during_grading(app, learner):
    await seed_topic(app, "G-A1-03", "A1")
    async with app.state.sessionmaker() as session:
        session.add(
            TopicProgress(
                user_id=learner, topic_id="G-A1-03", state="mastered", recent=[], updated_at=app.state.clock()
            )
        )
        await session.commit()
    correction = {
        "original": "I am late",
        "suggestion": "I'm late",
        "type": "grammar",
        "sub": "G2",
        "severity": "minor",
        "explanation": "x",
        "topic_id": "G-A1-03",
    }
    attempt_id = await _queued(app, learner)
    assert await _grade(app, attempt_id, DeletingGrader(app, learner, correction)) == "skipped"
    assert (await _get(app, attempt_id)).report is None
    async with app.state.sessionmaker() as session:
        assert (await session.get(TopicProgress, (learner, "G-A1-03"))).state == "mastered"
