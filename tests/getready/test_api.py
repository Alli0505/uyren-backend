from dataclasses import asdict
from datetime import timedelta

from sqlalchemy import func, select

from app.modules.content.models import TilmateTask
from app.modules.getready.starters import starters_for
from app.modules.getready.words import pick_words
from app.modules.mission.runs import MissionRun
from app.modules.practice.models import LearnerWord
from tests.answers.helpers import TASK, learner, send, wav
from tests.curriculum.test_path import curriculum, missions_by_task, user  # noqa: F401  (fixture)
from tests.practice.helpers import seed_words, word_row

FOOD_A1 = [
    word_row(f"w{i}", w, level="A1", core=True) for i, w in enumerate(["tea", "menu", "soup", "bread"])
]


def _keep(client, headers, ids, ref=TASK):
    return client.post(f"/v1/missions/{ref}/get-ready", headers=headers, json={"word_ids": ids})


async def _rows(app, user_id):
    async with app.state.sessionmaker() as session:
        return {
            w.word_id: w
            for w in (await session.scalars(select(LearnerWord).where(LearnerWord.user_id == user_id))).all()
        }


async def test_mission_has_get_ready_starters_and_words(app, client, sender):
    _, headers = await learner(app, client, sender)
    await seed_words(app, FOOD_A1)
    data = (await client.get(f"/v1/missions/{TASK}", headers=headers)).json()["data"]
    ready = data["get_ready"]
    assert ready["starters"] == [asdict(s) for s in starters_for("at_a_place", "A1")]
    assert [w["id"] for w in ready["words"]] == ["w0", "w1", "w2", "w3"]  # tea is on the card
    assert ready["words"][0] == {"id": "w0", "english": "tea", "meaning_kk": "kk:tea", "meaning_ru": "ru:tea"}


async def test_get_ready_is_null_without_starters_or_words(app, client, sender):
    _, headers = await learner(app, client, sender)
    async with app.state.sessionmaker() as session:
        row = await session.get(TilmateTask, TASK)
        row.type = "dance"
        await session.commit()
    data = (await client.get(f"/v1/missions/{TASK}", headers=headers)).json()["data"]
    assert data["get_ready"] is None


async def test_starters_without_words_still_show(app, client, sender):
    _, headers = await learner(app, client, sender)
    data = (await client.get(f"/v1/missions/{TASK}", headers=headers)).json()["data"]
    assert data["get_ready"]["words"] == [] and data["get_ready"]["starters"]


async def test_path_mission_gets_ready_from_its_task(app, client, sender, curriculum):  # noqa: F811
    _, headers = await user(client, sender)
    await seed_words(app, [word_row("f1", "family", theme="Family & people", level="A1", core=True)])
    mission = (await missions_by_task(app))["S-A1-FA-01"]
    by_path = (await client.get(f"/v1/missions/{mission.id}", headers=headers)).json()["data"]["get_ready"]
    by_task = (await client.get("/v1/missions/S-A1-FA-01", headers=headers)).json()["data"]["get_ready"]
    assert by_path == by_task and [w["id"] for w in by_path["words"]] == ["f1"]


async def test_keep_adds_only_this_tasks_words(app, client, sender):
    user_id, headers = await learner(app, client, sender)
    await seed_words(app, [*FOOD_A1, word_row("sp", "ball", theme="Sport", level="A1", core=True)])
    response = await _keep(client, headers, ["w0", "w1", "sp"])
    assert response.status_code == 200 and response.json()["data"] == {"added": 2}
    rows = await _rows(app, user_id)
    now = app.state.clock()
    assert set(rows) == {"w0", "w1"}
    assert all(r.source == "get_ready" and r.next_review_at == now + timedelta(days=1) for r in rows.values())


async def test_keep_is_idempotent_and_leaves_report_words_alone(app, client, sender):
    user_id, headers = await learner(app, client, sender)
    await seed_words(app, FOOD_A1)
    now = app.state.clock()
    async with app.state.sessionmaker() as session:
        session.add(
            LearnerWord(user_id=user_id, word_id="w0", source="report", seen_at=now, next_review_at=now)
        )
        await session.commit()
    assert (await _keep(client, headers, ["w0", "w1"])).json()["data"] == {"added": 1}
    assert (await _keep(client, headers, ["w0", "w1"])).json()["data"] == {"added": 0}
    rows = await _rows(app, user_id)
    assert rows["w0"].source == "report" and rows["w1"].source == "get_ready"


async def test_keep_rejects_more_than_twelve_ids(app, client, sender):
    _, headers = await learner(app, client, sender)
    response = await _keep(client, headers, [f"x{i}" for i in range(13)])
    assert response.status_code == 422


async def test_keep_unknown_or_placement_ref_is_404(app, client, sender):
    _, headers = await learner(app, client, sender)
    for ref in ("S-A1-ZZ-99", "placement"):
        response = await _keep(client, headers, ["w0"], ref=ref)
        assert response.status_code == 404 and response.json()["error"]["code"] == "mission_not_found"


async def test_keep_never_counts_a_mission(app, client, sender):
    _, headers = await learner(app, client, sender)
    await seed_words(app, FOOD_A1)
    await _keep(client, headers, ["w0"])
    async with app.state.sessionmaker() as session:
        assert await session.scalar(select(func.count()).select_from(MissionRun)) == 0
    assert (await send(client, headers, wav(5))).status_code == 202


async def test_keep_needs_sign_in(app, client, sender):
    response = await client.post(f"/v1/missions/{TASK}/get-ready", json={"word_ids": []})
    assert response.status_code == 401


async def test_view_words_match_the_picker(app, client, sender):
    user_id, headers = await learner(app, client, sender)
    await seed_words(app, FOOD_A1)
    data = (await client.get(f"/v1/missions/{TASK}", headers=headers)).json()["data"]
    async with app.state.sessionmaker() as session:
        expected = await pick_words(session, await session.get(TilmateTask, TASK), user_id)
    assert [w["id"] for w in data["get_ready"]["words"]] == [w.id for w in expected]


async def test_a_broken_get_ready_never_blocks_the_mission(app, client, sender, monkeypatch):
    _, headers = await learner(app, client, sender)

    async def broken(*_args, **_kwargs):
        raise ValueError("bad payload")

    monkeypatch.setattr("app.modules.getready.service.pick_words", broken)
    response = await client.get(f"/v1/missions/{TASK}", headers=headers)
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["get_ready"] is None and data["points"]
