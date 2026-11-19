"""A level check (task "placement") is never graded: no assessment row is created, re-queued or
partial-marked, and a leftover open row is closed by the sweeper so the grading backlog gauge recovers."""

import uuid

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from app.modules.assessment.models import RUNNING, Assessment
from app.modules.assessment.pipeline import assess_run, mark_partial, queue_assessment
from app.modules.assessment.stub import StubGrader
from app.modules.mission.runs import record_finish, record_start
from app.modules.mission.script import PLACEMENT_TASK_ID
from app.worker import MAX_TRIES, STUCK_RUNNING_AFTER, grade_run, sweep_stuck
from tests.assessment.helpers import GOOD, finished_run, signed_in


async def placement_run(app, user_id) -> uuid.UUID:
    async with app.state.sessionmaker() as session:
        run_id = await record_start(session, user_id, None, PLACEMENT_TASK_ID, now=app.state.clock())
        await record_finish(session, run_id, 3, ["p1", "p2", "p3"], 3, now=app.state.clock())
    return run_id


async def stuck_row(app, run_id) -> None:
    """What the dev database had: an exhausted `running` row for a level check."""
    now = app.state.clock()
    async with app.state.sessionmaker() as session:
        await session.execute(
            insert(Assessment).values(
                id=uuid.uuid4(),
                run_id=run_id,
                status=RUNNING,
                attempts=MAX_TRIES,
                queued_at=now,
                updated_at=now,
            )
        )
        await session.commit()


async def rows(app, run_id):
    async with app.state.sessionmaker() as session:
        return (await session.scalars(select(Assessment).where(Assessment.run_id == run_id))).all()


class Queue:
    def __init__(self) -> None:
        self.enqueued: list = []

    async def enqueue(self, run_id, retry_tag=None):
        self.enqueued.append(run_id)

    async def enqueue_purge(self, user_id, retry_tag=None):
        pass


async def test_queueing_a_level_check_creates_no_assessment(app, client, sender):
    user_id, _ = await signed_in(client, sender)
    run_id = await placement_run(app, user_id)

    async with app.state.sessionmaker() as session:
        await queue_assessment(session, run_id, now=app.state.clock())

    assert await rows(app, run_id) == []


async def test_the_sweeper_closes_an_open_level_check_assessment_instead_of_retrying_it(
    app, client, sender, clock
):
    user_id, _ = await signed_in(client, sender)
    placement = await placement_run(app, user_id)
    graded = await finished_run(app, user_id, GOOD)
    await stuck_row(app, placement)
    async with app.state.sessionmaker() as session:
        await queue_assessment(session, graded, now=clock())
    clock.advance(seconds=STUCK_RUNNING_AFTER.total_seconds() + 1)
    queue = Queue()

    summary = await sweep_stuck({"sessionmaker": app.state.sessionmaker, "clock": clock, "queue": queue})

    assert await rows(app, placement) == []
    assert queue.enqueued == [graded]  # the ordinary run is still re-queued
    assert summary["closed_placement"] == 1 and summary["gave_up"] == 0


async def test_mark_partial_and_grading_skip_a_level_check(app, client, sender, clock):
    user_id, _ = await signed_in(client, sender)
    run_id = await placement_run(app, user_id)
    await stuck_row(app, run_id)

    async with app.state.sessionmaker() as session:
        assert await mark_partial(session, run_id, clock()) is None
        assert await assess_run(session, run_id, StubGrader(), None, app.state.audio_store, clock()) is None
    ctx = {
        "sessionmaker": app.state.sessionmaker,
        "clock": clock,
        "grader": StubGrader(),
        "scorer": None,
        "audio": app.state.audio_store,
        "job_try": MAX_TRIES,
    }

    assert await grade_run(ctx, str(run_id)) == "skipped"
    assert await rows(app, run_id) == []
