import uuid

import pytest
from arq.worker import Retry
from sqlalchemy import select

from app.modules.assessment.models import Assessment
from app.modules.assessment.pipeline import queue_assessment
from app.modules.assessment.stub import StubGrader
from app.worker import BACKOFF_S, MAX_TRIES, grade_run
from tests.assessment.helpers import GOOD, finished_run, signed_in


def ctx_for(app, job_try=1, grader=None):
    return {
        "job_try": job_try,
        "sessionmaker": app.state.sessionmaker,
        "grader": grader or StubGrader(),
        "scorer": None,
        "audio": app.state.audio_store,
        "clock": app.state.clock,
    }


class BrokenGrader:
    name = "broken"

    async def grade(self, data):
        raise RuntimeError("model down")


async def status_of(app, run_id):
    async with app.state.sessionmaker() as session:
        return (await session.scalar(select(Assessment).where(Assessment.run_id == run_id))).status


async def test_job_grades_the_run(app, client):
    user_id, _ = await signed_in(client)
    run_id = await finished_run(app, user_id, GOOD)

    await grade_run(ctx_for(app), str(run_id))

    assert await status_of(app, run_id) == "done"


async def test_job_retries_with_backoff_then_gives_a_partial_report(app, client):
    user_id, _ = await signed_in(client)
    run_id = await finished_run(app, user_id, GOOD)
    async with app.state.sessionmaker() as session:
        await queue_assessment(session, run_id, now=app.state.clock())

    for attempt in range(1, MAX_TRIES):
        with pytest.raises(Retry) as retry:
            await grade_run(ctx_for(app, job_try=attempt, grader=BrokenGrader()), str(run_id))
        assert retry.value.defer_score == BACKOFF_S[attempt - 1] * 1000

    await grade_run(ctx_for(app, job_try=MAX_TRIES, grader=BrokenGrader()), str(run_id))

    assert await status_of(app, run_id) == "partial"


async def test_finishing_a_mission_queues_its_assessment(app, client):
    from app.modules.mission.catalog import DbRecorder
    from app.modules.mission.script import script_from_task
    from tests.content.fixtures import task

    queued = []

    async def after_finish(run_id):
        queued.append(run_id)

    user_id, _ = await signed_in(client)
    await finished_run(app, user_id, GOOD)
    recorder = DbRecorder(
        app.state.sessionmaker, app.state.clock, app.state.audio_store, after_finish=after_finish
    )
    run_id = await recorder.start(user_id, script_from_task(task("S-A1-PL-01")))

    await recorder.finish(run_id, 3, ["p1", "p2", "p3"], 3)

    assert queued == [run_id]


async def test_the_app_hook_creates_the_row_and_enqueues(app, client):
    user_id, _ = await signed_in(client)
    run_id = await finished_run(app, user_id, GOOD)

    await app.state.after_mission_finish(run_id)

    assert await status_of(app, run_id) == "queued"
    assert app.state.grading_queue.enqueued == [run_id]


async def test_report_endpoint_follows_the_assessment(app, client):
    user_id, headers = await signed_in(client)
    run_id = await finished_run(app, user_id, GOOD)

    queued = (await client.get(f"/v1/runs/{run_id}/report", headers=headers)).json()["data"]
    assert queued == {"status": "queued", "report": None, "content_erased": False}

    await grade_run(ctx_for(app), str(run_id))
    done = (await client.get(f"/v1/runs/{run_id}/report", headers=headers)).json()["data"]

    assert done["status"] == "done"
    report = done["report"]
    assert report["max_total"] == 10.0 and report["version"] == "six-skills-v1"
    assert [a["id"] for a in report["areas"]] == [
        "pronunciation",
        "intonation",
        "cover",
        "fluency",
        "grammar",
        "vocabulary",
    ]
    assert all(area["max"] == 10.0 for area in report["areas"])
    assert report["average"] == report["total"] and report["deduction"] == 0.0
    assert set(report["nicely_done"] + report["to_improve"]) == {
        a["id"] for a in report["areas"] if not a["not_scored"]
    }


async def test_someone_elses_report_is_not_found(app, client):
    owner, _ = await signed_in(client)
    run_id = await finished_run(app, owner, GOOD)
    _, stranger = await signed_in(client, account="learner-7019998877")

    response = await client.get(f"/v1/runs/{run_id}/report", headers=stranger)

    assert response.status_code == 404
    assert (await client.get(f"/v1/runs/{uuid.uuid4()}/report", headers=stranger)).status_code == 404


async def test_mistake_bank_lists_the_learners_own_mistakes(app, client):
    from app.modules.assessment.ports import GradeOutput
    from app.modules.assessment.report import Correction

    class Correcting:
        name = "t"

        async def grade(self, data):
            base = await StubGrader().grade(data)
            fix = Correction(turn=1, original="I want", better="I'd like", why_kk="к", why_ru="р")
            return GradeOutput("t", base.areas, [fix], "", "", [])

    user_id, headers = await signed_in(client)
    run_id = await finished_run(app, user_id, GOOD)
    await grade_run(ctx_for(app, grader=Correcting()), str(run_id))
    _, stranger = await signed_in(client, account="learner-7019998877")

    mine = (await client.get("/v1/mistakes", headers=headers)).json()["data"]
    theirs = (await client.get("/v1/mistakes", headers=stranger)).json()["data"]

    assert [m["better"] for m in mine["items"]] == ["I'd like"] and mine["items"][0]["original"] == "I want"
    assert theirs["items"] == []
