import uuid

import pytest
from sqlalchemy import update

from app.modules.content.writing_models import WritingTask
from app.modules.writing.models import GRADED, WritingAttempt
from app.modules.writing.pipeline import grade_attempt
from app.modules.writing.stub import StubWritingGrader
from tests.billing.helpers import grant_plus
from tests.practice.helpers import learner_at
from tests.writing.helpers import seed_writing

TEXT = (
    "Hi Dias,\nI am so sorry, I am late. My bus is very slow today because of the snow. "
    "I can come at six.\nAsel"
)


@pytest.fixture
async def learner(app, client):
    """A Plus learner: the fixture's writing tasks are off the path (docs/daily-sets-v1.md)."""
    async with app.state.sessionmaker() as session:
        await seed_writing(session, app.state.clock())
    user_id, headers = await learner_at(app, client, "A1")
    await grant_plus(app, user_id, app.state.clock())
    return user_id, headers


def body(text=TEXT, attempt_id=None, **over):
    return {"attempt_id": str(attempt_id or uuid.uuid4()), "text": text, "lang": "ru", **over}


async def send(client, headers, task_id="W-A1-01", **kw):
    return await client.post(f"/v1/writing/{task_id}/attempts", json=body(**kw), headers=headers)


async def grade(app, attempt_id):
    async with app.state.sessionmaker() as session:
        await grade_attempt(session, uuid.UUID(attempt_id), StubWritingGrader(), app.state.clock())


async def used_today(client, headers) -> int:
    """Texts counted for the signed-in learner."""
    from sqlalchemy import func, select

    app = client._transport.app
    async with app.state.sessionmaker() as session:
        count = await session.scalar(
            select(func.count()).select_from(WritingAttempt).where(WritingAttempt.counted_at.is_not(None))
        )
    return int(count or 0)


async def test_get_task_hides_the_model_until_a_graded_attempt(app, client, learner):
    _, headers = learner
    view = (await client.get("/v1/writing/W-A1-01", headers=headers)).json()["data"]
    assert view["task"]["prompt_en"].startswith("You are meeting your friend Dias")
    assert view["task"]["words_min"] == 25 and view["task"]["type_kk"] == "Хабарлама"
    assert view["model"] is None and view["attempts"] == [] and view["last_text"] is None
    sent = (await send(client, headers)).json()["data"]
    await grade(app, sent["attempt_id"])
    view = (await client.get("/v1/writing/W-A1-01", headers=headers)).json()["data"]
    assert view["model"]["text_en"].startswith("Hi Dias")
    assert view["attempts"][0]["status"] == GRADED and view["attempts"][0]["total"] is not None
    assert view["last_text"] == TEXT


async def test_send_queues_and_counts(app, client, learner):
    _, headers = learner
    response = await send(client, headers)
    assert response.status_code == 202
    data = response.json()["data"]
    assert data["status"] == "queued"
    assert app.state.grading_queue.writing == [uuid.UUID(data["attempt_id"])]
    assert await used_today(client, headers) == 1


async def test_too_short_answers_at_once_and_does_not_count(app, client, learner):
    _, headers = learner
    response = await send(client, headers, text="Hi Dias sorry")
    assert response.status_code == 200
    assert response.json()["data"] | {"attempt_id": None} == {
        "attempt_id": None,
        "status": "too_short",
        "word_count": 3,
    }
    assert await used_today(client, headers) == 0
    assert app.state.grading_queue.writing == []


async def test_a_free_learner_writing_off_the_path_is_refused_with_402(app, client):
    async with app.state.sessionmaker() as session:
        await seed_writing(session, app.state.clock())
    _, headers = await learner_at(app, client, "A1")
    response = await send(client, headers)
    assert response.status_code == 402 and response.json()["error"]["code"] == "quota_exceeded"


async def test_a_plus_learner_has_no_daily_count_of_texts(client, learner):
    _, headers = learner
    for _ in range(12):
        assert (await send(client, headers)).status_code == 202


async def test_resend_same_attempt_id_returns_stored_and_claims_once(app, client, learner):
    _, headers = learner
    attempt_id = uuid.uuid4()
    first = await send(client, headers, attempt_id=attempt_id)
    again = await send(client, headers, attempt_id=attempt_id)
    assert again.status_code == 202 and again.json()["data"]["attempt_id"] == str(attempt_id)
    await grade(app, first.json()["data"]["attempt_id"])
    after = await send(client, headers, attempt_id=attempt_id)
    assert after.status_code == 200 and after.json()["data"]["status"] == GRADED
    assert await used_today(client, headers) == 1
    assert app.state.grading_queue.writing == [attempt_id]


async def test_attempt_id_reused_for_another_task_is_409(client, learner):
    _, headers = learner
    attempt_id = uuid.uuid4()
    await send(client, headers, attempt_id=attempt_id)
    response = await send(client, headers, task_id="W-A1-02", attempt_id=attempt_id)
    assert response.status_code == 409 and response.json()["error"]["code"] == "attempt_conflict"


async def test_text_over_4000_chars_or_3x_max_words_is_422(client, learner):
    _, headers = learner
    too_many_words = " ".join(["word"] * 121)  # W-A1-01: max 40 words
    response = await send(client, headers, text=too_many_words)
    assert response.status_code == 422 and response.json()["error"]["code"] == "text_too_long"
    response = await send(client, headers, text="a" * 4001)
    assert response.status_code == 422


async def test_report_carries_history_of_earlier_attempts(app, client, learner):
    user_id, headers = learner
    await grant_plus(app, user_id, app.state.clock())
    first = (await send(client, headers)).json()["data"]["attempt_id"]
    await grade(app, first)
    app.state.clock.advance(minutes=5)
    second = (await send(client, headers, text=TEXT + " See you!")).json()["data"]["attempt_id"]
    await grade(app, second)
    one = (await client.get(f"/v1/writing/attempts/{first}", headers=headers)).json()["data"]
    two = (await client.get(f"/v1/writing/attempts/{second}", headers=headers)).json()["data"]
    assert one["status"] == GRADED and one["report"]["history"] == []
    assert two["report"]["history"] == [one["report"]["total"]]
    assert two["task_id"] == "W-A1-01"


async def test_queued_attempt_has_no_report_yet(client, learner):
    _, headers = learner
    attempt_id = (await send(client, headers)).json()["data"]["attempt_id"]
    data = (await client.get(f"/v1/writing/attempts/{attempt_id}", headers=headers)).json()["data"]
    assert data == {
        "attempt_id": attempt_id,
        "task_id": "W-A1-01",
        "status": "queued",
        "report": None,
        "content_erased": False,
    }


async def test_other_learners_attempt_is_404(client, learner):
    _, headers = learner
    attempt_id = (await send(client, headers)).json()["data"]["attempt_id"]
    _, other = await learner_at(client._transport.app, client, "A1", account="learner-7015550199")
    response = await client.get(f"/v1/writing/attempts/{attempt_id}", headers=other)
    assert response.status_code == 404 and response.json()["error"]["code"] == "attempt_not_found"


async def test_retired_task_is_404(app, client, learner):
    _, headers = learner
    async with app.state.sessionmaker() as session:
        await session.execute(
            update(WritingTask).where(WritingTask.id == "W-A1-02").values(retired_at=app.state.clock())
        )
        await session.commit()
    for response in (
        await client.get("/v1/writing/W-A1-02", headers=headers),
        await send(client, headers, task_id="W-A1-02"),
        await client.get("/v1/writing/W-NOPE", headers=headers),
    ):
        assert response.status_code == 404 and response.json()["error"]["code"] == "task_not_found"


async def test_mission_id_is_kept_only_for_its_own_writing_mission(app, client, learner):
    _, headers = learner
    response = await send(client, headers, mission_id=str(uuid.uuid4()))
    async with app.state.sessionmaker() as session:
        attempt = await session.get(WritingAttempt, uuid.UUID(response.json()["data"]["attempt_id"]))
        assert attempt.mission_id is None


async def test_same_attempt_id_sent_twice_at_once_counts_once_and_never_402(app, client, learner):
    import asyncio

    _, headers = learner
    attempt_id = uuid.uuid4()
    first, second = await asyncio.gather(
        send(client, headers, attempt_id=attempt_id), send(client, headers, attempt_id=attempt_id)
    )
    assert sorted([first.status_code, second.status_code]) == [202, 202]
    assert await used_today(client, headers) == 1


async def test_model_answer_reaches_the_app_from_tilmates_fields(app, client, learner):
    _, headers = learner
    sent = (await send(client, headers)).json()["data"]
    await grade(app, sent["attempt_id"])
    model = (await client.get("/v1/writing/W-A1-01", headers=headers)).json()["data"]["model"]
    assert model["text_en"].startswith("Hi Dias,\nSorry, I'm late!")
    assert model["notes_kk"][0] == "Hi + атымен басталады."
    assert model["notes_ru"][0] == "Начало Hi + имя."


async def test_copying_tilmates_model_answer_is_stopped(client, learner):
    _, headers = learner
    copied = (
        "Hi Dias,\nSorry, I'm late! My bus is very slow today because there is a lot of traffic in the "
        "city centre. I can be there at quarter past five. Please wait for me at the door.\nAsel"
    )
    response = await send(client, headers, text=copied)
    assert response.status_code == 200 and response.json()["data"]["status"] == "copied"
