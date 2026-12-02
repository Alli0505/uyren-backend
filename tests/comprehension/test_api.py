import uuid

from sqlalchemy import func, select

from app.modules.comprehension.models import ComprehensionRun
from app.modules.library.models import LibraryItem
from app.modules.mission.runs import MissionRun
from tests.answers.helpers import learner, send, wav
from tests.comprehension.helpers import listening_row, reading_row, seed_items
from tests.practice.helpers import learner_at

LISTEN = "/v1/comprehension/listening/L-A1-01"
READ = "/v1/comprehension/reading/R-A2-01"


async def _runs(app, user_id):
    async with app.state.sessionmaker() as session:
        return (
            await session.scalars(select(ComprehensionRun).where(ComprehensionRun.user_id == user_id))
        ).all()


async def test_listening_view_has_audio_lines_and_questions(app, client, sender):
    _, headers = await learner_at(app, client, sender)
    await seed_items(app, "listening", [listening_row()])
    data = (await client.get(LISTEN, headers=headers)).json()["data"]
    assert data["source"] == "listening" and data["id"] == "L-A1-01"
    assert data["audio_url"].endswith("L-A1-01.m4a?v=1")
    assert data["lines"][1] == {
        "n": 2,
        "name": "Aruzhan",
        "text": "Can you buy some apples?",
        "start_ms": 3300,
        "end_ms": 7400,
    }
    q = data["questions"][0]
    assert q["q_no"] == 1 and q["mode"] == "choice" and q["prompt"] == "Where is Aruzhan?"
    assert q["options"][0] == {"text": "on the bus", "correct": True, "explanation_ru": "Верно: on the bus."}
    assert q["evidence"] == "on the bus" and q["evidence_line"] == 2
    assert (data["title_kk"], data["title_ru"]) == ("Заголовок L-A1-01", "Заголовок L-A1-01")


async def test_reading_view_has_text_offsets_and_matching_texts(app, client, sender):
    _, headers = await learner_at(app, client, sender)
    row = reading_row()
    row["texts"] = [{"key": "A", "text": "Cooking", "start": 0, "end": 7}]
    row["instruction"] = "Which class is each sentence about? Choose A, B or C."
    await seed_items(app, "reading", [row])
    data = (await client.get(READ, headers=headers)).json()["data"]
    assert data["text_en"] == "Nick got up late, so he ran."
    assert data["texts"] == [{"key": "A", "text": "Cooking"}]
    assert data["instruction"].startswith("Which class")
    gap = data["questions"][1]
    assert gap["mode"] == "type" and gap["accepted"] == ["aren't"] and gap["options"] == []
    assert (data["questions"][0]["ev_start"], data["questions"][0]["ev_end"]) == (5, 16)


async def test_kk_type_title_falls_back_to_ru(app, client, sender):
    _, headers = await learner_at(app, client, sender)
    await seed_items(app, "reading", [reading_row()])
    first, second = (await client.get(READ, headers=headers)).json()["data"]["questions"]
    assert first["type_title_kk"] == "Мәтінде не айтылған?"
    assert (second["type_title_kk"], second["type_title_ru"]) == ("Вставь слово", "Вставь слово")


async def test_retired_or_unknown_item_is_404(app, client, sender):
    _, headers = await learner_at(app, client, sender)
    await seed_items(app, "listening", [listening_row()])
    async with app.state.sessionmaker() as session:
        (await session.get(LibraryItem, ("listening", "L-A1-01"))).retired_at = app.state.clock()
        await session.commit()
    for path in (LISTEN, "/v1/comprehension/listening/L-NOPE", "/v1/comprehension/grammar_items/x"):
        response = await client.get(path, headers=headers)
        assert response.status_code == 404 and response.json()["error"]["code"] == "item_not_found", path


async def test_results_marks_and_stores_a_run(app, client, sender):
    user_id, headers = await learner_at(app, client, sender)
    await seed_items(app, "listening", [listening_row()])
    body = {
        "answers": [
            {"q_no": 1, "answer": "on the bus"},
            {"q_no": 2, "answer": "pears"},
            {"q_no": 3, "answer": " grandma "},
        ]
    }
    response = await client.post(f"{LISTEN}/results", headers=headers, json=body)
    assert response.status_code == 200 and response.json()["data"] == {"correct": 2, "total": 3}
    (run,) = await _runs(app, user_id)
    assert (run.source, run.item_id, run.correct, run.total, run.item_hash) == (
        "listening",
        "L-A1-01",
        2,
        3,
        "h-L-A1-01",
    )
    assert run.answers == {"1": "on the bus", "2": "pears", "3": " grandma "} and run.mission_id is None


async def test_typed_gap_is_marked_like_practice(app, client, sender):
    _, headers = await learner_at(app, client, sender)
    await seed_items(app, "reading", [reading_row()])
    body = {"answers": [{"q_no": 1, "answer": "He got up late."}, {"q_no": 2, "answer": "  Aren’t "}]}
    assert (await client.post(f"{READ}/results", headers=headers, json=body)).json()["data"] == {
        "correct": 2,
        "total": 2,
    }


async def test_unanswered_question_is_422(app, client, sender):
    user_id, headers = await learner_at(app, client, sender)
    await seed_items(app, "reading", [reading_row()])
    body = {"answers": [{"q_no": 1, "answer": "He got up late."}, {"q_no": 9, "answer": "x"}]}
    response = await client.post(f"{READ}/results", headers=headers, json=body)
    assert response.status_code == 422 and response.json()["error"]["code"] == "answers_incomplete"
    assert await _runs(app, user_id) == []


async def test_mission_id_kept_only_if_it_points_at_the_item(app, client, sender):
    from app.modules.content.sync import sync_speaking
    from app.modules.curriculum.models import Mission
    from tests.content.test_sync import StubClient
    from tests.curriculum.test_path_comprehension import FAMILY, _items, _publish

    user_id, headers = await learner_at(app, client, sender)
    async with app.state.sessionmaker() as session:
        await sync_speaking(session, StubClient("s1", FAMILY), now=app.state.clock())
    await _items(app)
    await _publish(app)
    async with app.state.sessionmaker() as session:
        mission_id = await session.scalar(select(Mission.id).where(Mission.library_id == "L-A1-01"))
    answers = [{"q_no": n, "answer": "x"} for n in (1, 2, 3)]
    await client.post(
        f"{LISTEN}/results", headers=headers, json={"answers": answers, "mission_id": str(mission_id)}
    )
    await client.post(
        f"{LISTEN}/results", headers=headers, json={"answers": answers, "mission_id": str(uuid.uuid4())}
    )
    first, second = sorted(await _runs(app, user_id), key=lambda r: r.mission_id is None)
    assert first.mission_id == mission_id and second.mission_id is None


async def test_never_counts_a_mission(app, client, sender):
    _, headers = await learner(app, client, sender)
    await seed_items(app, "listening", [listening_row()])
    answers = [{"q_no": n, "answer": "x"} for n in (1, 2, 3)]
    assert (
        await client.post(f"{LISTEN}/results", headers=headers, json={"answers": answers})
    ).status_code == 200
    async with app.state.sessionmaker() as session:
        assert await session.scalar(select(func.count()).select_from(MissionRun)) == 0
    assert (await send(client, headers, wav(5))).status_code == 202


async def test_needs_sign_in(app, client):
    assert (await client.get(LISTEN)).status_code == 401
    assert (await client.post(f"{LISTEN}/results", json={"answers": []})).status_code == 401
