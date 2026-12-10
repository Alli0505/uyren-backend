import uuid
from datetime import timedelta

import pytest
from arq.worker import Retry
from sqlalchemy import update

from app.modules.writing.models import FAILED, GRADED, QUEUED, WritingAttempt
from app.modules.writing.quota import claim_attempt
from app.modules.writing.stub import StubWritingGrader
from app.worker import MAX_TRIES, grade_writing, sweep_writing
from tests.billing.helpers import grant_plus
from tests.practice.helpers import learner_at
from tests.writing.helpers import new_attempt, seed_writing


class BrokenGrader:
    name = "broken"

    async def grade(self, data):
        raise RuntimeError("model down")


class Queue:
    def __init__(self) -> None:
        self.writing: list[tuple[uuid.UUID, str | None]] = []

    async def enqueue_writing(self, attempt_id, retry_tag=None):
        self.writing.append((attempt_id, retry_tag))


def ctx_for(app, job_try=1, grader=None, queue=None):
    return {
        "job_try": job_try,
        "sessionmaker": app.state.sessionmaker,
        "writing_grader": grader or StubWritingGrader(),
        "clock": app.state.clock,
        "queue": queue or Queue(),
    }


@pytest.fixture
async def attempt_id(app, client):
    async with app.state.sessionmaker() as session:
        await seed_writing(session, app.state.clock())
    user_id, _ = await learner_at(app, client, "A1")
    await grant_plus(app, user_id, app.state.clock())  # off the path: Plus may write (docs/daily-sets-v1.md)
    attempt = new_attempt(user_id, text="Hi Dias, I am sorry, my bus is late. I can come at six.\nAsel")
    async with app.state.sessionmaker() as session:
        await claim_attempt(session, attempt, app.state.clock())
    return attempt.id


async def _status(app, attempt_id) -> WritingAttempt:
    async with app.state.sessionmaker() as session:
        return await session.get(WritingAttempt, attempt_id)


async def test_job_grades_the_attempt(app, attempt_id):
    assert await grade_writing(ctx_for(app), str(attempt_id)) == GRADED


async def test_job_retries_then_gives_the_day_back(app, attempt_id):
    with pytest.raises(Retry):
        await grade_writing(ctx_for(app, grader=BrokenGrader()), str(attempt_id))
    assert await grade_writing(ctx_for(app, MAX_TRIES, BrokenGrader()), str(attempt_id)) == FAILED
    attempt = await _status(app, attempt_id)
    assert attempt.status == FAILED and attempt.counted_at is None


async def test_sweeper_requeues_stuck_attempts_and_gives_up_after_the_last_try(app, attempt_id):
    queue = Queue()
    later = app.state.clock() + timedelta(minutes=3)
    ctx = {**ctx_for(app, queue=queue), "clock": lambda: later}
    assert await sweep_writing(ctx) == {"requeued": 1, "failed": 0}
    assert [a for a, _ in queue.writing] == [attempt_id]
    assert (await _status(app, attempt_id)).status == QUEUED
    async with app.state.sessionmaker() as session:
        await session.execute(
            update(WritingAttempt).where(WritingAttempt.id == attempt_id).values(tries=MAX_TRIES)
        )
        await session.commit()
    much_later = later + timedelta(minutes=3)
    assert await sweep_writing({**ctx, "clock": lambda: much_later}) == {"requeued": 0, "failed": 1}
    assert (await _status(app, attempt_id)).status == FAILED


async def test_a_failed_try_goes_back_to_the_queue(app, attempt_id):
    with pytest.raises(Retry):
        await grade_writing(ctx_for(app, grader=BrokenGrader()), str(attempt_id))
    assert (await _status(app, attempt_id)).status == QUEUED
    assert await grade_writing(ctx_for(app, job_try=2), str(attempt_id)) == GRADED
