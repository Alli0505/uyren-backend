import uuid
from datetime import timedelta

import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr
from sqlalchemy import text as sql

from app.core.config import Settings
from app.main import create_app
from app.modules.assessment.pipeline import queue_assessment
from app.modules.ops import scrape
from app.modules.ops.job_stats import REMINDERS_KEY, publish_reminder_run
from tests.assessment.helpers import GOOD, finished_run, signed_in
from tests.conftest import TEST_DB_URL, FakeQueue, FakeSender
from tests.ops.helpers import value
from tests.prod_settings import PROD

METRICS_TOKEN = "m" * 40


async def scrape_text(client, headers=None) -> str:
    response = await client.get("/metrics", headers=headers or {})
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("text/plain")
    return response.text


async def test_metrics_are_open_in_dev_and_test_without_a_token(client):
    text = await scrape_text(client)

    assert "uyren_mission_sockets_active" in text
    assert value(text, "uyren_api_start_time_seconds") > 0


def app_with(settings: Settings, redis):
    return create_app(
        settings, redis=redis, sender=FakeSender(), grading_queue=FakeQueue(), purge_queue=FakeQueue()
    )


async def test_a_metrics_token_is_required_once_set(_schema, settings, redis):
    app = app_with(settings.model_copy(update={"metrics_token": SecretStr(METRICS_TOKEN)}), redis)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        missing = await client.get("/metrics")
        wrong = await client.get("/metrics", headers={"Authorization": "Bearer nope"})
        text = await scrape_text(client, {"Authorization": f"Bearer {METRICS_TOKEN}"})
    await app.state.engine.dispose()

    assert missing.status_code == 401 and wrong.status_code == 401
    assert missing.json()["error"]["code"] == "unauthorized"
    assert value(text, "uyren_auth_failures_total", reason="unauthorized") == 2


async def test_without_a_token_the_endpoint_does_not_exist_in_prod(redis):
    prod = Settings(**{**PROD, "database_url": TEST_DB_URL})
    app = app_with(prod, redis)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/metrics")
    await app.state.engine.dispose()

    assert response.status_code == 404


def test_prod_refuses_a_short_metrics_token():
    with pytest.raises(ValueError, match="UYREN_METRICS_TOKEN"):
        Settings(**PROD, metrics_token="short")


def test_an_empty_metrics_token_is_unset():
    assert Settings(_env_file=None, env="test", metrics_token="  ").metrics_token is None


async def test_requests_are_labelled_by_route_template_not_raw_path(client):
    run_id = uuid.uuid4()
    await client.get(f"/v1/runs/{run_id}/report")
    await client.get("/no/such/path/123")

    text = await scrape_text(client)

    template = "/v1/runs/{run_id}/report"
    assert value(text, "uyren_http_requests_total", method="GET", route=template, status="401") == 1
    assert value(text, "uyren_http_requests_total", route="<unmatched>", status="404") == 1
    assert str(run_id) not in text and "/no/such/path" not in text
    assert value(text, "uyren_auth_failures_total", reason="token_invalid") == 1


async def test_the_latency_histogram_counts_each_request(client):
    await client.get("/health")
    await client.get("/health")

    text = await scrape_text(client)

    assert value(text, "uyren_http_request_duration_seconds_count", method="GET", route="/health") == 2
    assert value(text, "uyren_http_request_duration_seconds_bucket", route="/health", le="+Inf") == 2


async def test_an_unhandled_error_counts_as_a_500(app):
    @app.get("/boom")
    async def boom() -> None:
        raise RuntimeError("boom")

    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        assert (await client.get("/boom")).status_code == 500
        text = await scrape_text(client)

    assert value(text, "uyren_http_requests_total", route="/boom", status="500") == 1


async def test_the_grading_backlog_is_read_from_the_database(app, client, sender, clock):
    user_id, _ = await signed_in(client, sender)
    run_id = await finished_run(app, user_id, GOOD)
    async with app.state.sessionmaker() as session:
        await queue_assessment(session, run_id, now=clock())
    clock.advance(minutes=11)

    text = await scrape_text(client)

    assert value(text, "uyren_assessments", status="queued") == 1
    assert value(text, "uyren_assessments", status="done") == 0
    assert value(text, "uyren_assessments_oldest_open_age_seconds") == 660
    assert value(text, "uyren_metrics_source_up", source="db") == 1


async def test_no_backlog_reads_zero(client):
    text = await scrape_text(client)

    assert value(text, "uyren_assessments_oldest_open_age_seconds") == 0


async def test_the_last_reminder_run_is_read_from_redis(app, client, clock):
    stats = {"due": 5, "sent": 3, "failed": 1, "skipped": 0, "errors": 1, "disabled": 2}
    await publish_reminder_run(app.state.redis, clock(), stats)

    text = await scrape_text(client)

    assert value(text, "uyren_reminders_last_run_timestamp_seconds") == clock().timestamp()
    assert value(text, "uyren_reminders_last_run_learners", outcome="sent") == 3
    assert value(text, "uyren_reminders_last_run_learners", outcome="errors") == 1
    assert value(text, "uyren_reminders_last_run_devices_disabled") == 2
    assert value(text, "uyren_metrics_source_up", source="redis") == 1


async def test_no_reminder_run_reads_zero(client):
    text = await scrape_text(client)

    assert value(text, "uyren_reminders_last_run_timestamp_seconds") == 0


async def test_a_garbled_reminder_record_is_ignored(app, client):
    await app.state.redis.hset(REMINDERS_KEY, mapping={"finished_at": "soon", "sent": "x"})

    text = await scrape_text(client)

    assert value(text, "uyren_reminders_last_run_timestamp_seconds") == 0
    assert value(text, "uyren_metrics_source_up", source="redis") == 1


async def test_a_failing_source_is_reported_and_the_scrape_still_answers(client, monkeypatch):
    async def broken(*_args, **_kwargs):
        raise ConnectionError("down")

    monkeypatch.setattr(scrape, "_assessment_rows", broken)
    monkeypatch.setattr(scrape, "read_reminder_run", broken)

    text = await scrape_text(client)

    assert value(text, "uyren_metrics_source_up", source="db") == 0
    assert value(text, "uyren_metrics_source_up", source="redis") == 0


async def test_publishing_a_reminder_run_tolerates_a_missing_redis(clock):
    await publish_reminder_run(None, clock(), {"sent": 1})


async def test_old_finished_assessments_are_not_counted(app, client, sender, clock):
    user_id, _ = await signed_in(client, sender)
    run_id = await finished_run(app, user_id, GOOD)
    async with app.state.sessionmaker() as session:
        await queue_assessment(session, run_id, now=clock() - timedelta(hours=3))
        await session.execute(
            sql("UPDATE assessments SET status = 'done', finished_at = :t").bindparams(
                t=clock() - timedelta(hours=2)
            )
        )
        await session.commit()

    text = await scrape_text(client)

    assert value(text, "uyren_assessments", status="done") == 0
    assert value(text, "uyren_assessments_oldest_open_age_seconds") == 0
