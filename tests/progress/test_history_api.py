"""`/v1/history`: every finished mission of the learner, any skill, newest first, scores out of 10."""

import uuid
from datetime import timedelta

from app.modules.comprehension.models import ComprehensionRun
from app.modules.writing.models import GRADED, GRADING, OFF_TOPIC, WritingAttempt
from tests.assessment.helpers import signed_in
from tests.curriculum.sets_helpers import seed_sets
from tests.progress.test_progress_api import NOW, finish_at

HOUR = timedelta(hours=1)


async def _comprehension(app, user_id, source, item_id, correct, total, when):
    run = ComprehensionRun(
        user_id=user_id,
        source=source,
        item_id=item_id,
        answers={"1": "a"},
        correct=correct,
        total=total,
        item_hash="stale",  # not the seeded item's hash: the questions changed since
        finished_at=when,
    )
    async with app.state.sessionmaker() as session:
        session.add(run)
        await session.commit()
        return run.id


async def _writing(app, user_id, task_id, status, total, when):
    attempt = WritingAttempt(
        id=uuid.uuid4(),
        user_id=user_id,
        task_id=task_id,
        text="t",
        lang="ru",
        pasted_chars=0,
        status=status,
        word_count=30,
        total=total,
        band="at" if status == GRADED else None,
        created_at=when,
        updated_at=when,
        graded_at=when if status == GRADED else None,
    )
    async with app.state.sessionmaker() as session:
        session.add(attempt)
        await session.commit()
    return attempt.id


async def _history(client, headers, query=""):
    response = await client.get(f"/v1/history{query}", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()["data"]


async def _every_kind(app, client):
    """One finished mission of each skill, an hour apart: writing newest, speaking oldest."""
    user_id, headers = await signed_in(client)
    # Speaking first: its own task sync must not be undone by the sets' one.
    run_id = await finish_at(app, user_id, NOW - 4 * HOUR)
    await seed_sets(app, {"A1": 1})
    listened = await _comprehension(app, user_id, "listening", "L-A1-01", 2, 3, NOW - 3 * HOUR)
    read = await _comprehension(app, user_id, "reading", "R-A1-001", 3, 3, NOW - 2 * HOUR)
    wrote = await _writing(app, user_id, "W-A1-01", GRADED, 7.5, NOW - HOUR)
    return user_id, headers, {"speaking": run_id, "listening": listened, "reading": read, "writing": wrote}


async def test_history_lists_every_skill_newest_first_with_scores_out_of_10(app, client):
    _, headers, ids = await _every_kind(app, client)

    items = (await _history(client, headers))["items"]

    assert [i["kind"] for i in items] == ["writing", "reading", "listening", "speaking"]
    by_kind = {i["kind"]: i for i in items}
    assert by_kind["writing"]["title"] == "Title W-A1-01"
    assert by_kind["writing"]["score"] == 7.5  # writing is stored out of 10
    assert by_kind["writing"]["status"] == "done"
    assert by_kind["writing"]["open"] == {"task_id": "W-A1-01", "attempt_id": str(ids["writing"])}
    assert by_kind["reading"]["score"] == 10.0
    assert by_kind["listening"]["title"] == "Title L-A1-01"
    assert by_kind["listening"]["score"] == 6.7  # 2 of 3 correct
    result = by_kind["listening"]["open"]["result"]
    assert by_kind["listening"]["open"]["source"] == "listening"
    assert by_kind["listening"]["open"]["item_id"] == "L-A1-01"
    assert (result["correct"], result["total"], result["item_changed"]) == (2, 3, True)
    runs = (await client.get("/v1/runs", headers=headers)).json()["data"]["items"]
    speaking = by_kind["speaking"]
    assert speaking["title"] == "At the café"
    assert speaking["open"] == {"run_id": str(ids["speaking"])}
    assert speaking["score"] == round(runs[0]["total"] * 10 / runs[0]["max_total"], 1)
    assert all(i["finished_at"] for i in items)


async def test_history_pages_across_skills(app, client):
    _, headers, _ = await _every_kind(app, client)

    first = await _history(client, headers, "?limit=3")
    second = await _history(client, headers, f"?limit=3&before={first['next']}")

    assert [i["kind"] for i in first["items"]] == ["writing", "reading", "listening"]
    assert [i["kind"] for i in second["items"]] == ["speaking"]
    assert second["next"] is None


async def test_a_text_being_graded_or_refused_has_no_score(app, client):
    await seed_sets(app, {"A1": 1})
    user_id, headers = await signed_in(client)
    await _writing(app, user_id, "W-A1-01", GRADING, None, NOW - HOUR)
    await _writing(app, user_id, "W-A1-02", OFF_TOPIC, None, NOW - 2 * HOUR)

    items = (await _history(client, headers))["items"]

    assert [(i["status"], i["score"]) for i in items] == [("grading", None), ("no_score", None)]


async def test_history_hides_other_learners_work(app, client):
    await seed_sets(app, {"A1": 1})
    _, headers = await signed_in(client)
    stranger_id, stranger = await signed_in(client, "learner-7015550199")
    await _comprehension(app, stranger_id, "listening", "L-A1-01", 1, 3, NOW)

    assert (await _history(client, headers))["items"] == []
    assert len((await _history(client, stranger))["items"]) == 1


async def test_a_bad_cursor_is_refused(app, client):
    _, headers = await signed_in(client)

    response = await client.get("/v1/history?before=not-a-cursor", headers=headers)

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_cursor"
