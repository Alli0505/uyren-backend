import httpx
import pytest

from app.modules.content.client import ContentUnavailable, TilmateClient
from tests.content.fixtures import task


def client_for(handler):
    return TilmateClient(
        httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="https://api.tilmate.kz/v1")
    )


async def test_reads_the_speaking_version():
    def handler(request):
        assert request.url.path == "/v1/version_writing_speaking"
        return httpx.Response(
            200, json=[{"writing_version": "w1", "speaking_version": "s9", "checked_on": "2026-11-18"}]
        )

    assert await client_for(handler).speaking_version() == "s9"


async def test_downloads_all_tasks_in_one_ordered_request():
    seen = {}

    def handler(request):
        seen.update(dict(request.url.params))
        return httpx.Response(200, json=[task("S-A1-PL-01"), task("S-A1-PL-02")])

    tasks = await client_for(handler).speaking_tasks()

    assert [t["id"] for t in tasks] == ["S-A1-PL-01", "S-A1-PL-02"]
    assert seen["order"] == "level_ord,type_ord,id"
    assert seen["limit"] == "1000"


async def test_rows_missing_required_fields_are_skipped():
    broken = task("S-A1-PL-03")
    del broken["points_en"]

    def handler(request):
        return httpx.Response(200, json=[task("S-A1-PL-01"), broken, {"id": 7}])

    tasks = await client_for(handler).speaking_tasks()

    assert [t["id"] for t in tasks] == ["S-A1-PL-01"]


async def test_published_only_filters_on_status():
    seen = {}

    def handler(request):
        seen.update(dict(request.url.params))
        return httpx.Response(200, json=[])

    await client_for(handler).speaking_tasks(published_only=True)

    assert seen["status"] == "eq.published"


@pytest.mark.parametrize("response", [httpx.Response(503), httpx.Response(200, text="<html>sinkhole</html>")])
async def test_bad_answers_become_content_unavailable(response):
    def handler(request):
        return response

    with pytest.raises(ContentUnavailable):
        await client_for(handler).speaking_version()


async def test_network_failure_becomes_content_unavailable():
    def handler(request):
        raise httpx.ConnectError("no route")

    with pytest.raises(ContentUnavailable):
        await client_for(handler).speaking_tasks()


async def test_more_than_one_page_is_fetched_with_offsets():
    calls = []

    def handler(request):
        offset = int(request.url.params.get("offset", "0"))
        calls.append(offset)
        size = 1000 if offset == 0 else 3
        return httpx.Response(200, json=[task(f"S-A1-PL-{offset + i:04d}") for i in range(size)])

    tasks = await client_for(handler).speaking_tasks()

    assert calls == [0, 1000]
    assert len(tasks) == 1003
