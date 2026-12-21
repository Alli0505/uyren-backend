"""Regression tests from the assessment review: stuck jobs, re-grading, maths, unfinished runs."""

from sqlalchemy import func, select

from app.modules.assessment.models import Assessment, Mistake
from app.modules.assessment.pipeline import assess_run, mark_partial, queue_assessment
from app.modules.assessment.ports import GradeOutput, PronunciationResult
from app.modules.assessment.report import Area, Correction, total_for
from app.modules.assessment.stub import StubGrader
from app.worker import MAX_TRIES, STUCK_QUEUED_AFTER, STUCK_RUNNING_AFTER, sweep_stuck
from tests.assessment.helpers import GOOD, finished_run, signed_in


class Correcting:
    name = "t"

    async def grade(self, data):
        base = await StubGrader().grade(data)
        return GradeOutput("t", base.areas, [Correction(turn=1, original="a", better="b")], "", "", [])


async def assessment(app, run_id):
    async with app.state.sessionmaker() as session:
        return await session.scalar(select(Assessment).where(Assessment.run_id == run_id))


async def test_a_done_run_is_not_graded_again_and_mistakes_are_not_duplicated(app, client):
    user_id, _ = await signed_in(client)
    run_id = await finished_run(app, user_id, GOOD)
    async with app.state.sessionmaker() as session:
        await queue_assessment(session, run_id, now=app.state.clock())
        first = await assess_run(
            session, run_id, Correcting(), None, app.state.audio_store, now=app.state.clock()
        )
        again = await assess_run(
            session, run_id, Correcting(), None, app.state.audio_store, now=app.state.clock()
        )
        mistakes = await session.scalar(select(func.count()).select_from(Mistake))

    assert again.total == first.total and mistakes == 1
    assert (await assessment(app, run_id)).attempts == 1


async def test_a_late_partial_never_overwrites_a_done_report(app, client):
    user_id, _ = await signed_in(client)
    run_id = await finished_run(app, user_id, GOOD)
    async with app.state.sessionmaker() as session:
        await queue_assessment(session, run_id, now=app.state.clock())
        await assess_run(session, run_id, StubGrader(), None, app.state.audio_store, now=app.state.clock())
        result = await mark_partial(session, run_id, now=app.state.clock())

    assert result.status == "done"
    assert (await assessment(app, run_id)).status == "done"


async def test_sweeper_requeues_stuck_rows_and_gives_up_after_the_last_try(app, client, clock):
    user_id, _ = await signed_in(client)
    queued_run = await finished_run(app, user_id, GOOD)
    running_run = await finished_run(app, user_id, GOOD)
    exhausted_run = await finished_run(app, user_id, GOOD)
    fresh_run = await finished_run(app, user_id, GOOD)
    async with app.state.sessionmaker() as session:
        for run_id in (queued_run, running_run, exhausted_run):
            await queue_assessment(session, run_id, now=clock())
        rows = {a.run_id: a for a in (await session.scalars(select(Assessment))).all()}
        rows[running_run].status, rows[running_run].attempts = "running", 1
        rows[exhausted_run].status, rows[exhausted_run].attempts = "running", MAX_TRIES
        await session.commit()
    clock.advance(seconds=max(STUCK_QUEUED_AFTER, STUCK_RUNNING_AFTER).total_seconds() + 1)
    async with app.state.sessionmaker() as session:
        await queue_assessment(session, fresh_run, now=clock())

    enqueued = []

    class Queue:
        async def enqueue(self, run_id, retry_tag=None):
            enqueued.append(run_id)

    ctx = {"sessionmaker": app.state.sessionmaker, "clock": clock, "queue": Queue()}
    summary = await sweep_stuck(ctx)

    assert sorted(map(str, enqueued)) == sorted(map(str, [queued_run, running_run]))
    assert (await assessment(app, exhausted_run)).status == "partial"
    assert (await assessment(app, fresh_run)).status == "queued"
    assert summary == {"requeued": 2, "gave_up": 1, "purges": 0, "closed_placement": 0}


async def test_enqueue_failure_after_finish_is_logged_and_left_for_the_sweeper(app, client, caplog):
    class DownQueue:
        async def enqueue(self, run_id, retry_tag=None):
            raise ConnectionError("redis down")

    user_id, _ = await signed_in(client)
    run_id = await finished_run(app, user_id, GOOD)
    app.state.grading_queue = DownQueue()

    await app.state.after_mission_finish(run_id)

    assert (await assessment(app, run_id)).status == "queued"
    assert "sweeper will retry" in caplog.text


def test_nothing_scored_gives_no_total():
    assert total_for([Area(id="pronunciation", score=None, not_scored=True)]) is None


async def test_measured_scores_are_clamped_and_keep_their_max(app, client):
    class Scorer:
        async def score(self, audio, level):
            return PronunciationResult(accuracy=130, fluency=-5, prosody=None)

    user_id, _ = await signed_in(client)
    run_id = await finished_run(app, user_id, GOOD)
    async with app.state.sessionmaker() as session:
        await queue_assessment(session, run_id, now=app.state.clock())
        report = await assess_run(
            session, run_id, StubGrader(), Scorer(), app.state.audio_store, now=app.state.clock()
        )

    scores = {a.id: (a.score, a.max, a.not_scored) for a in report.areas}
    assert scores["pronunciation"] == (10.0, 10.0, False) and scores["fluency"] == (0.0, 10.0, False)
    assert scores["intonation"] == (None, 10.0, True)  # no prosody: not scored, never copied from fluency


async def test_report_of_an_unfinished_run_says_so(app, client):
    from app.modules.mission.runs import record_start

    user_id, headers = await signed_in(client)
    await finished_run(app, user_id, GOOD)
    async with app.state.sessionmaker() as session:
        run_id = await record_start(session, user_id, None, "S-A1-PL-01", now=app.state.clock())

    data = (await client.get(f"/v1/runs/{run_id}/report", headers=headers)).json()["data"]

    assert data == {"status": "unfinished", "report": None, "content_erased": False}


async def test_sweeper_grades_finished_runs_that_never_got_an_assessment_row(app, client, clock):
    user_id, _ = await signed_in(client)
    orphan = await finished_run(app, user_id, GOOD)  # finished, but queue_assessment never ran
    clock.advance(seconds=STUCK_QUEUED_AFTER.total_seconds() + 1)
    enqueued = []

    class Queue:
        async def enqueue(self, run_id, retry_tag=None):
            enqueued.append(run_id)

    summary = await sweep_stuck({"sessionmaker": app.state.sessionmaker, "clock": clock, "queue": Queue()})

    assert enqueued == [orphan] and summary["requeued"] == 1
    assert (await assessment(app, orphan)).status == "queued"


async def test_a_run_with_no_stored_turns_gets_a_partial_report_not_a_zero(app, client):
    user_id, _ = await signed_in(client)
    run_id = await finished_run(app, user_id, [])
    async with app.state.sessionmaker() as session:
        await queue_assessment(session, run_id, now=app.state.clock())
        report = await assess_run(
            session, run_id, StubGrader(), None, app.state.audio_store, now=app.state.clock()
        )

    assert report.status == "partial" and report.total is None and report.band is None
