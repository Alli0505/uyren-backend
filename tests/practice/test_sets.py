"""GET /v1/practice/grammar/{topic_id} (docs/practice-v1.md)."""

from collections import Counter

from app.modules.practice.models import PracticeAttempt, PracticeSet
from tests.practice.helpers import item_row, learner_at, mixed_items, seed_topic

TOPIC = "G-A2-07"


async def _get(client, headers, topic=TOPIC):
    return await client.get(f"/v1/practice/grammar/{topic}", headers=headers)


async def test_set_has_ten_offered_items_easy_first_and_mixed_formats(app, client):
    items = [*mixed_items(TOPIC, 30), item_row(TOPIC, 99, offered=False, difficulty=0)]
    await seed_topic(app, TOPIC, "A2", items)
    _, headers = await learner_at(app, client, "A2")

    response = await _get(client, headers)

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["topic"] == {
        "id": TOPIC,
        "level": "A2",
        "name_kk": f"Тақырып {TOPIC}",
        "name_ru": f"Тема {TOPIC}",
    }
    served = data["items"]
    assert len(served) == 10
    assert f"{TOPIC}-gap_choice-0099" not in {i["id"] for i in served}
    assert max(Counter(i["format"] for i in served).values()) <= 2
    difficulties = [int(i["id"].split("-")[-1]) % 3 + 1 for i in served]
    assert difficulties == sorted(difficulties)
    assert data["set_id"]


async def test_items_answered_before_are_skipped_when_enough_others(app, client):
    await seed_topic(app, TOPIC, "A2", mixed_items(TOPIC, 30))
    user_id, headers = await learner_at(app, client, "A2")
    first = {i["id"] for i in (await _get(client, headers)).json()["data"]["items"]}
    await _answer_all(app, user_id, first)

    second = {i["id"] for i in (await _get(client, headers)).json()["data"]["items"]}

    assert not first & second


async def test_sets_walk_through_every_item_of_the_topic_before_any_repeats(app, client):
    await seed_topic(app, TOPIC, "A2", mixed_items(TOPIC, 30))
    user_id, headers = await learner_at(app, client, "A2")
    seen: list[set[str]] = []
    for _ in range(3):
        served = {i["id"] for i in (await _get(client, headers)).json()["data"]["items"]}
        seen.append(served)
        # Long ago: an item answered once is still not served again while unseen ones remain.
        await _answer_all(app, user_id, served, days_ago=40)

    assert not seen[0] & seen[1]
    assert seen[0] | seen[1] | seen[2] == {i["id"] for i in mixed_items(TOPIC, 30)}


async def test_once_every_item_is_seen_the_longest_unseen_come_back_first(app, client):
    await seed_topic(app, TOPIC, "A2", mixed_items(TOPIC, 20))
    user_id, headers = await learner_at(app, client, "A2")
    first = {i["id"] for i in (await _get(client, headers)).json()["data"]["items"]}
    await _answer_all(app, user_id, first, days_ago=20)
    second = {i["id"] for i in (await _get(client, headers)).json()["data"]["items"]}
    await _answer_all(app, user_id, second, days_ago=10)

    third = {i["id"] for i in (await _get(client, headers)).json()["data"]["items"]}

    assert third == first


async def test_small_or_recently_done_topic_falls_back_to_recent_items(app, client):
    await seed_topic(app, TOPIC, "A2", mixed_items(TOPIC, 3))
    user_id, headers = await learner_at(app, client, "A2")
    first = {i["id"] for i in (await _get(client, headers)).json()["data"]["items"]}
    assert len(first) == 3
    await _answer_all(app, user_id, first)

    again = {i["id"] for i in (await _get(client, headers)).json()["data"]["items"]}

    assert again == first


async def test_topic_without_items_is_no_items_404(app, client):
    await seed_topic(app, TOPIC, "A2", [item_row(TOPIC, 1, offered=False)])
    _, headers = await learner_at(app, client, "A2")

    response = await _get(client, headers)

    assert response.status_code == 404 and response.json()["error"]["code"] == "no_items"


async def test_topic_two_levels_above_is_404_one_above_is_allowed(app, client):
    await seed_topic(app, "G-B1-01", "B1", mixed_items("G-B1-01", 6))
    await seed_topic(app, "G-B2-01", "B2", mixed_items("G-B2-01", 6))
    _, headers = await learner_at(app, client, "A2")

    assert (await _get(client, headers, "G-B1-01")).status_code == 200
    blocked = await _get(client, headers, "G-B2-01")
    assert blocked.status_code == 404 and blocked.json()["error"]["code"] == "topic_not_found"


async def test_unknown_topic_is_404(app, client):
    _, headers = await learner_at(app, client, "A2")

    response = await _get(client, headers, "G-Z9-99")

    assert response.status_code == 404 and response.json()["error"]["code"] == "topic_not_found"


async def test_signed_out_is_401(client):
    assert (await client.get(f"/v1/practice/grammar/{TOPIC}")).status_code == 401


async def test_retired_items_are_never_served(app, client):
    items = mixed_items(TOPIC, 6)
    retired = {items[0]["id"], items[1]["id"]}
    await seed_topic(app, TOPIC, "A2", items, retired=retired)
    _, headers = await learner_at(app, client, "A2")

    served = {i["id"] for i in (await _get(client, headers)).json()["data"]["items"]}

    assert len(served) == 4 and not served & retired


async def test_a_learner_without_a_level_practises_at_a1(app, client):
    from tests.assessment.helpers import signed_in

    await seed_topic(app, "G-A2-01", "A2", mixed_items("G-A2-01", 6))
    await seed_topic(app, "G-B1-02", "B1", mixed_items("G-B1-02", 6))
    _, headers = await signed_in(client, "learner-7015550199")

    assert (await _get(client, headers, "G-A2-01")).status_code == 200
    assert (await _get(client, headers, "G-B1-02")).status_code == 404


async def _answer_all(app, user_id, item_ids, days_ago: int = 0):
    from datetime import timedelta

    now = app.state.clock() - timedelta(days=days_ago)
    async with app.state.sessionmaker() as session:
        practice_set = PracticeSet(
            user_id=user_id,
            kind="topic",
            topic_id=TOPIC,
            item_ids=sorted(item_ids),
            created_at=now,
            posted_at=now,
        )
        session.add(practice_set)
        await session.flush()
        session.add_all(
            PracticeAttempt(
                set_id=practice_set.id, user_id=user_id, item_id=i, topic_id=TOPIC, correct=True, at=now
            )
            for i in item_ids
        )
        await session.commit()
