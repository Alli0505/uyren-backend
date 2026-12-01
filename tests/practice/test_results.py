"""POST /v1/practice/grammar/{set_id}/results (docs/practice-v1.md)."""

import asyncio

from sqlalchemy import func, select

from app.modules.practice.models import PracticeAttempt, TopicProgress
from tests.practice.helpers import item_row, learner_at, seed_topic

TOPIC = "G-A2-07"


async def _set(app, client, sender, items=None, retired=frozenset(), phone="+77015550101"):
    items = items or [item_row(TOPIC, n, "gap_choice", difficulty=1) for n in range(5)]
    await seed_topic(app, TOPIC, "A2", items, retired=retired)
    user_id, headers = await learner_at(app, client, sender, "A2", phone=phone)
    data = (await client.get(f"/v1/practice/grammar/{TOPIC}", headers=headers)).json()["data"]
    return user_id, headers, data


def _answers(data, right=True, lang="ru"):
    return [
        {"item_id": i["id"], "lang": lang, "answer": "baked" if right else "baking"} for i in data["items"]
    ]


async def _post(client, headers, set_id, answers):
    return await client.post(
        f"/v1/practice/grammar/{set_id}/results", headers=headers, json={"answers": answers}
    )


async def _attempts(app, user_id):
    async with app.state.sessionmaker() as session:
        return (
            await session.scalars(select(PracticeAttempt).where(PracticeAttempt.user_id == user_id))
        ).all()


async def test_results_are_marked_on_server_and_stored(app, client, sender):
    user_id, headers, data = await _set(app, client, sender)
    answers = _answers(data)
    answers[0]["answer"] = "baking"  # the phone may claim anything; the server marks it

    response = await _post(client, headers, data["set_id"], answers)

    assert response.status_code == 200
    summary = response.json()["data"]
    assert summary == {"correct": 4, "total": 5, "topic": {"id": TOPIC, "state": "practising"}}
    stored = await _attempts(app, user_id)
    assert sorted(a.correct for a in stored) == [False, True, True, True, True]
    async with app.state.sessionmaker() as session:
        row = await session.get(TopicProgress, (user_id, TOPIC))
    assert len(row.recent) == 5


async def test_resend_returns_same_summary_and_stores_once(app, client, sender):
    user_id, headers, data = await _set(app, client, sender)

    first = await _post(client, headers, data["set_id"], _answers(data))
    second = await _post(client, headers, data["set_id"], _answers(data, right=False))

    assert first.json()["data"] == second.json()["data"]
    assert len(await _attempts(app, user_id)) == 5


async def test_two_posts_at_once_store_one_set_of_attempts(app, client, sender):
    user_id, headers, data = await _set(app, client, sender)

    responses = await asyncio.gather(
        _post(client, headers, data["set_id"], _answers(data)),
        _post(client, headers, data["set_id"], _answers(data)),
    )

    assert [r.status_code for r in responses] == [200, 200]
    assert responses[0].json()["data"] == responses[1].json()["data"]
    assert len(await _attempts(app, user_id)) == 5


async def test_retired_item_is_skipped_not_counted(app, client, sender):
    user_id, headers, data = await _set(app, client, sender)
    gone = data["items"][0]["id"]
    await seed_topic(
        app, TOPIC, "A2", [item_row(TOPIC, n, "gap_choice", difficulty=1) for n in range(5)], retired={gone}
    )

    summary = (await _post(client, headers, data["set_id"], _answers(data))).json()["data"]

    assert summary["total"] == 4 and summary["correct"] == 4
    assert gone not in {a.item_id for a in await _attempts(app, user_id)}


async def test_answers_for_items_outside_the_set_are_ignored(app, client, sender):
    user_id, headers, data = await _set(app, client, sender)
    answers = [*_answers(data), {"item_id": "G-A2-07-gap_choice-0999", "lang": "ru", "answer": "baked"}]

    summary = (await _post(client, headers, data["set_id"], answers)).json()["data"]

    assert summary["total"] == 5


async def test_other_learners_set_is_404(app, client, sender):
    _, _, data = await _set(app, client, sender)
    _, other = await learner_at(app, client, sender, "A2", phone="+77015550202")

    response = await _post(client, other, data["set_id"], _answers(data))

    assert response.status_code == 404 and response.json()["error"]["code"] == "set_not_found"


async def test_kk_answers_are_marked_in_kazakh(app, client, sender):
    user_id, headers, data = await _set(app, client, sender)

    summary = (await _post(client, headers, data["set_id"], _answers(data, lang="kk"))).json()["data"]

    assert summary["correct"] == 5
    async with app.state.sessionmaker() as session:
        assert await session.scalar(select(func.count()).select_from(PracticeAttempt)) == 5


async def test_item_changed_since_served_is_skipped_not_counted(app, client, sender):
    from app.modules.library.models import LibraryItem

    user_id, headers, data = await _set(app, client, sender)
    changed = data["items"][0]["id"]
    async with app.state.sessionmaker() as session:
        item = await session.get(LibraryItem, ("grammar_items", changed))
        item.payload_hash = "changed-by-the-nightly-sync"
        await session.commit()

    summary = (await _post(client, headers, data["set_id"], _answers(data))).json()["data"]

    assert summary["total"] == 4
    assert changed not in {a.item_id for a in await _attempts(app, user_id)}


async def test_nothing_markable_leaves_the_topic_untouched(app, client, sender):
    user_id, headers, data = await _set(app, client, sender)

    summary = (await _post(client, headers, data["set_id"], [])).json()["data"]

    assert summary == {"correct": 0, "total": 0, "topic": {"id": TOPIC, "state": "new"}}
    async with app.state.sessionmaker() as session:
        assert await session.get(TopicProgress, (user_id, TOPIC)) is None
