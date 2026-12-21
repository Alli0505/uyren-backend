"""The nightly job around `erase_expired`: its schedule, setting and retries."""

import logging

import pytest
from arq.worker import Retry
from pydantic import ValidationError

from app.core.config import Settings
from app.worker import MAX_TRIES, WorkerSettings, erase_expired_job
from tests.practice.helpers import learner_at
from tests.retention.helpers import graded_run, run_dir, run_row


class BrokenStore:
    async def delete_run(self, run_id):
        raise PermissionError("read-only volume")

    async def runs_saved_before(self, cutoff):
        raise PermissionError("read-only volume")


def ctx_for(app, job_try=1, audio=None, **over):
    return {
        "job_try": job_try,
        "sessionmaker": app.state.sessionmaker,
        "audio": audio or app.state.audio_store,
        "clock": app.state.clock,
        "retention_days": app.state.settings.retention_days,
        **over,
    }


@pytest.fixture
async def old_run(app, client, clock):
    user_id, _ = await learner_at(app, client, "A1")
    run_id = await graded_run(app, user_id)
    clock.advance(days=app.state.settings.retention_days, seconds=1)
    return run_id


def test_the_job_runs_every_night():
    job = next(j for j in WorkerSettings.cron_jobs if j.coroutine is erase_expired_job)

    assert isinstance(job.hour, int) and isinstance(job.minute, int) and job.weekday is None


def test_the_period_is_a_setting_that_cannot_break_the_promise():
    assert Settings(_env_file=None, env="test").retention_days == 365
    assert Settings(_env_file=None, env="test", retention_days=180).retention_days == 180
    for days in (0, 29, 366):
        with pytest.raises(ValidationError):
            Settings(_env_file=None, env="test", retention_days=days)


async def test_the_job_erases_and_reports_what_it_did(app, old_run):
    summary = await erase_expired_job(ctx_for(app))

    assert summary["runs"] == 1 and summary["failed"] == 0
    assert not run_dir(app, old_run).exists()


async def test_the_job_uses_the_setting(app, client, clock):
    user_id, _ = await learner_at(app, client, "A1")
    run_id = await graded_run(app, user_id)
    clock.advance(days=40)

    assert (await erase_expired_job(ctx_for(app)))["runs"] == 0
    assert (await erase_expired_job(ctx_for(app, retention_days=30)))["runs"] == 1
    assert not run_dir(app, run_id).exists()


async def test_failures_are_retried_then_left_for_the_next_night(app, old_run, caplog):
    for attempt in range(1, MAX_TRIES):
        with pytest.raises(Retry):
            await erase_expired_job(ctx_for(app, job_try=attempt, audio=BrokenStore()))
    with caplog.at_level(logging.ERROR, logger="uyren.worker"):
        summary = await erase_expired_job(ctx_for(app, job_try=MAX_TRIES, audio=BrokenStore()))

    assert summary["failed"] >= 1 and "next night" in caplog.text
    assert (await run_row(app, old_run)).content_erased_at is None
    assert (await erase_expired_job(ctx_for(app)))["runs"] == 1  # the next night


async def test_an_outage_is_retried_too(app, old_run):
    def no_database():
        raise ConnectionRefusedError("postgres is down")

    with pytest.raises(Retry):
        await erase_expired_job(ctx_for(app, sessionmaker=no_database))
    summary = await erase_expired_job(ctx_for(app, job_try=MAX_TRIES, sessionmaker=no_database))

    assert summary["failed"] >= 1
