"""Learner content is erased after the promised 12 months; progress stays (docs/retention-v1.md)."""

import logging
import shutil
import uuid

import pytest
from sqlalchemy import func, select, update

from app.modules.assessment.report import stored_report
from app.modules.beta.models import Feedback
from app.modules.comprehension.models import ComprehensionRun
from app.modules.mission.runs import MissionRun
from app.modules.mission.script import PLACEMENT_TASK_ID
from app.modules.placement.service import learner_level_view, set_level
from app.modules.progress.history import full_history
from app.modules.progress.service import progress
from app.modules.retention import erase
from app.modules.retention.erase import erase_expired
from app.modules.writing.models import WritingAttempt
from tests.assessment.helpers import signed_in
from tests.practice.helpers import learner_at
from tests.retention.helpers import (
    age_files,
    answered_clip,
    get_row,
    graded_run,
    mistakes_of,
    report_of,
    run_dir,
    run_row,
    sent_feedback,
    turns_of,
)
from tests.writing.helpers import graded_attempt, seed_writing

RETENTION_DAYS = 365
WRITING_REPORT = {
    "status": "graded",
    "task_id": "W-A1-01",
    "level": "A1",
    "lang": "ru",
    "word_count": 6,
    "max_total": 10,
    "total": 7.0,
    "band": "almost",
    "band_label": "Почти A1",
    "scores": {"content": 2.5, "grammar": 1.5},
    "summary": "Dias will understand you",
    "criteria": {"content": [{"code": "C1", "why": ["you said sorry to Dias"], "score": 0.5}]},
    "strengths": ["You said sorry"],
    "corrections": [{"original": "I late", "suggestion": "I am late", "start": 0, "end": 6}],
    "praise": [{"original": "sorry", "comment": "polite", "start": 9, "end": 14}],
    "priorities": [{"text": "Use to be"}],
    "improved_text": "Hi Dias, sorry, I am late.",
    "grader": "stub",
    "provisional": True,
}


async def sweep(app, days: int = RETENTION_DAYS, store=None):
    return await erase_expired(
        app.state.sessionmaker, store or app.state.audio_store, app.state.clock(), days
    )


@pytest.fixture
async def learner(app, client):
    async with app.state.sessionmaker() as session:
        await seed_writing(session, app.state.clock())
    return await learner_at(app, client, "A1")


async def test_nothing_is_erased_just_before_the_limit(app, learner, clock):
    user_id, _ = learner
    run_id = await graded_run(app, user_id)
    attempt_id = await graded_attempt(app, user_id, report=WRITING_REPORT)
    clip_id = await answered_clip(app, user_id)
    feedback_id = await sent_feedback(app, user_id)
    before = await report_of(app, run_id)
    clock.advance(days=RETENTION_DAYS, seconds=-1)

    result = await sweep(app)

    assert result.total_erased == 0 and result.failed == 0
    assert run_dir(app, run_id).exists()
    assert all(t.text and t.audio_key for t in await turns_of(app, run_id))
    assert await report_of(app, run_id) == before
    assert len(await mistakes_of(app, run_id)) >= 1
    assert (await get_row(app, WritingAttempt, attempt_id)).text
    assert (await get_row(app, ComprehensionRun, clip_id)).answers
    assert await get_row(app, Feedback, feedback_id) is not None


async def test_a_run_just_past_the_limit_loses_its_content_and_keeps_its_scores(app, learner, clock):
    user_id, _ = learner
    run_id = await graded_run(app, user_id)
    before, run_before = await report_of(app, run_id), await run_row(app, run_id)
    clock.advance(days=RETENTION_DAYS, seconds=1)

    result = await sweep(app)

    assert result.erased["runs"] == 1 and result.failed == 0
    assert not run_dir(app, run_id).exists()
    turns = await turns_of(app, run_id)
    assert len(turns) == 3
    for turn in turns:
        assert (turn.text, turn.languages, turn.words, turn.audio_key) == ("", {}, None, None)
    assert [t.duration_ms for t in turns] == [3000, 5000, 5000]  # minutes spoken stay
    assert await mistakes_of(app, run_id) == []
    after = await report_of(app, run_id)
    assert after["total"] == before["total"] and after["band"] == before["band"]
    assert {a["id"]: a["score"] for a in after["areas"]} == {a["id"]: a["score"] for a in before["areas"]}
    kept = stored_report(after)
    assert not (kept.turns or kept.corrections or kept.praise or kept.priorities or kept.points)
    assert "plov" not in str(after)
    run = await run_row(app, run_id)
    assert run.content_erased_at == clock()
    assert run.finished_at == run_before.finished_at and run.points_covered == run_before.points_covered


async def test_writing_answers_and_feedback_just_past_the_limit(app, learner, clock):
    user_id, _ = learner
    attempt_id = await graded_attempt(app, user_id, total=7.0, report=WRITING_REPORT)
    clip_id = await answered_clip(app, user_id)
    feedback_id = await sent_feedback(app, user_id)
    clock.advance(days=RETENTION_DAYS, seconds=1)

    result = await sweep(app)

    assert result.erased["texts"] == result.erased["answers"] == result.erased["feedback"] == 1
    attempt = await get_row(app, WritingAttempt, attempt_id)
    assert attempt.text == "" and attempt.total == 7.0 and attempt.band == "almost"
    assert attempt.report["scores"] == WRITING_REPORT["scores"]
    for private in ("Dias", "sorry", "late", "polite", "to be"):
        assert private not in str(attempt.report)
    clip = await get_row(app, ComprehensionRun, clip_id)
    assert clip.answers == {} and (clip.correct, clip.total) == (1, 2)
    assert await get_row(app, Feedback, feedback_id) is None


async def test_only_what_is_old_enough_goes(app, learner, clock):
    user_id, _ = learner
    old = await graded_run(app, user_id)
    clock.advance(days=2)
    recent = await graded_run(app, user_id)
    clock.advance(days=RETENTION_DAYS - 1)

    result = await sweep(app)

    assert result.erased["runs"] == 1
    assert not run_dir(app, old).exists() and run_dir(app, recent).exists()
    assert (await run_row(app, recent)).content_erased_at is None


async def test_level_checks_and_unfinished_runs_are_covered(app, learner, clock):
    user_id, _ = learner
    level_check, unfinished = await graded_run(app, user_id), await graded_run(app, user_id)
    async with app.state.sessionmaker() as session:
        await session.execute(
            update(MissionRun).where(MissionRun.id == level_check).values(tilmate_task_id=PLACEMENT_TASK_ID)
        )
        await session.execute(update(MissionRun).where(MissionRun.id == unfinished).values(finished_at=None))
        await session.commit()
    clock.advance(days=RETENTION_DAYS, seconds=1)

    await sweep(app)

    for run_id in (level_check, unfinished):
        assert all(t.text == "" for t in await turns_of(app, run_id))
        assert not run_dir(app, run_id).exists()


async def test_progress_level_and_path_do_not_change(app, client, learner, clock):
    user_id, headers = learner
    await graded_run(app, user_id)
    await graded_attempt(app, user_id, total=7.0, report=WRITING_REPORT)
    await answered_clip(app, user_id)
    clock.advance(days=RETENTION_DAYS, seconds=1)

    async def seen():
        async with app.state.sessionmaker() as session:
            history = await full_history(session, user_id, 20, None)
            scores = [(i["kind"], i["status"], i["score"], i["band"]) for i in history["items"]]
            return (
                await progress(session, user_id, "A1", clock()),
                await learner_level_view(session, user_id),
                scores,
            )

    before = await seen()
    assert (await sweep(app)).total_erased == 3

    assert await seen() == before
    assert before[0]["totals"]["missions"] == 3


async def test_running_again_changes_nothing(app, learner, clock):
    user_id, _ = learner
    run_id = await graded_run(app, user_id)
    await graded_attempt(app, user_id, report=WRITING_REPORT)
    await answered_clip(app, user_id)
    clock.advance(days=RETENTION_DAYS, seconds=1)
    await sweep(app)
    first, erased_at = await report_of(app, run_id), clock()
    clock.advance(days=1)

    again = await sweep(app)

    assert again.total_erased == 0 and again.failed == 0
    assert await report_of(app, run_id) == first
    assert (await run_row(app, run_id)).content_erased_at == erased_at


async def test_missing_files_do_not_stop_the_erasure(app, learner, clock):
    user_id, _ = learner
    whole, partly = await graded_run(app, user_id), await graded_run(app, user_id)
    shutil.rmtree(run_dir(app, whole))
    next(run_dir(app, partly).iterdir()).unlink()
    clock.advance(days=RETENTION_DAYS, seconds=1)

    result = await sweep(app)

    assert result.erased["runs"] == 2 and result.failed == 0
    assert not run_dir(app, partly).exists()


async def test_no_audio_folder_at_all_is_fine(app, learner, clock):
    result = await sweep(app)

    assert result.total_erased == 0 and result.failed == 0


async def test_batches_cover_a_backlog_larger_than_one(app, learner, clock, monkeypatch):
    monkeypatch.setattr(erase, "BATCH_SIZE", 2)
    user_id, _ = learner
    for _ in range(5):  # the same moment: the page cursor must not skip ties
        await answered_clip(app, user_id)
    clock.advance(days=RETENTION_DAYS, seconds=1)

    assert (await sweep(app)).erased["answers"] == 5


class BrokenFor:
    """The real store, failing for one run."""

    def __init__(self, store, run_id: uuid.UUID) -> None:
        self._store, self._run_id = store, run_id

    async def delete_run(self, run_id):
        if run_id == self._run_id:
            raise PermissionError("read-only volume")
        await self._store.delete_run(run_id)

    async def runs_saved_before(self, cutoff):
        return await self._store.runs_saved_before(cutoff)


async def test_one_failure_is_logged_and_retried_and_the_rest_goes_on(app, learner, clock, caplog):
    user_id, _ = learner
    bad = await graded_run(app, user_id)
    clock.advance(seconds=1)
    good = await graded_run(app, user_id)
    clock.advance(days=RETENTION_DAYS, seconds=1)

    with caplog.at_level(logging.ERROR, logger="uyren.retention"):
        result = await sweep(app, store=BrokenFor(app.state.audio_store, bad))

    assert result.failed >= 1 and result.erased["runs"] == 1
    assert str(bad) in caplog.text and "plov" not in caplog.text
    assert not run_dir(app, good).exists()
    # Its rows still point at the file, so the next try finds it again.
    assert (await run_row(app, bad)).content_erased_at is None
    assert all(t.audio_key for t in await turns_of(app, bad))

    retry = await sweep(app)

    assert retry.erased["runs"] == 1 and retry.failed == 0
    assert not run_dir(app, bad).exists()


async def test_old_recordings_no_run_points_at_are_erased_too(app, learner, clock):
    orphan, fresh = uuid.uuid4(), uuid.uuid4()
    await app.state.audio_store.save_turn(orphan, 1, b"RIFF")
    age_files(run_dir(app, orphan), clock())
    clock.advance(days=RETENTION_DAYS, seconds=1)
    await app.state.audio_store.save_turn(fresh, 1, b"RIFF")
    age_files(run_dir(app, fresh), clock())

    result = await sweep(app)

    assert result.erased["orphan_recordings"] == 1
    assert not run_dir(app, orphan).exists() and run_dir(app, fresh).exists()


async def test_unexpected_names_in_the_audio_folder_are_left_alone(app, clock):
    stray = run_dir(app, uuid.uuid4()).parent / "lost+found"
    stray.mkdir(parents=True)
    a_file = stray.parent / str(uuid.uuid4())
    a_file.write_bytes(b"not a run")
    age_files(stray.parent, clock())
    clock.advance(days=RETENTION_DAYS, seconds=1)

    result = await sweep(app)

    assert stray.exists() and a_file.exists() and result.failed == 0


async def test_the_app_is_told_the_content_is_gone(app, client, learner, clock):
    user_id, _ = learner
    clock.advance(days=-RETENTION_DAYS)  # access tokens dated after the real today are refused
    run_id = await graded_run(app, user_id)
    attempt_id = await graded_attempt(app, user_id, report=WRITING_REPORT)

    async def read():
        _, headers = await signed_in(client, "learner-7015550101")
        paths = (f"/v1/runs/{run_id}/report", f"/v1/writing/attempts/{attempt_id}", "/v1/writing/W-A1-01")
        replies = [(await client.get(path, headers=headers)).json() for path in paths]
        assert [r["error"] for r in replies] == [None] * 3
        return [r["data"] for r in replies], headers

    (report, attempt, task), _ = await read()
    assert report["content_erased"] is False and attempt["content_erased"] is False
    assert task["last_text"]
    clock.advance(days=RETENTION_DAYS, seconds=1)
    await sweep(app)

    (report, attempt, task), headers = await read()

    assert report["content_erased"] is True and report["report"]["total"] is not None
    assert attempt["content_erased"] is True and attempt["report"]["total"] == 7.0
    assert task["last_text"] is None and task["model"] is not None
    audio = await client.get(f"/v1/runs/{run_id}/turns/1/audio", headers=headers)
    assert audio.status_code == 404


async def test_run_rows_are_never_deleted(app, client, learner, clock):
    user_id, _ = learner
    await graded_run(app, user_id)
    clock.advance(days=RETENTION_DAYS, seconds=1)
    await sweep(app)

    async with app.state.sessionmaker() as session:
        assert await session.scalar(select(func.count()).select_from(MissionRun)) == 1


async def test_an_erased_level_check_shows_no_made_up_level(app, client, learner, clock):
    user_id, _ = learner
    clock.advance(days=-RETENTION_DAYS)
    run_id = await graded_run(app, user_id)
    async with app.state.sessionmaker() as session:
        await session.execute(
            update(MissionRun).where(MissionRun.id == run_id).values(tilmate_task_id=PLACEMENT_TASK_ID)
        )
        await set_level(session, user_id, "B1", "placement", clock(), run_id)
    _, headers = await signed_in(client, "learner-7015550101")
    path = f"/v1/runs/{run_id}/placement"
    assert (await client.get(path, headers=headers)).status_code == 200
    clock.advance(days=RETENTION_DAYS, seconds=1)
    await sweep(app)
    _, headers = await signed_in(client, "learner-7015550101")

    assert (await client.get(path, headers=headers)).status_code == 404
    assert (await client.get("/v1/level", headers=headers)).json()["data"]["level"] == "B1"
