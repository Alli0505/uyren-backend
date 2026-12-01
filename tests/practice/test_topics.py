"""GET /v1/practice/grammar/topics: the "practise a topic" list (docs/practice-v1.md)."""

from app.modules.practice.mastery import apply_results
from app.modules.practice.models import TopicProgress
from tests.practice.helpers import learner_at, seed_topic


async def test_topics_list_order_and_states(app, client, sender):
    await seed_topic(app, "G-A1-01", "A1", ord_=1)
    for n in range(1, 5):
        await seed_topic(app, f"G-A2-0{n}", "A2", ord_=n)
    await seed_topic(app, "G-B1-01", "B1")
    user_id, headers = await learner_at(app, client, sender, "A2")
    now = app.state.clock()
    async with app.state.sessionmaker() as session:
        session.add(apply_results(None, user_id, "G-A2-03", [True, False], now.date(), now))
        session.add(apply_results(None, user_id, "G-A2-04", [False, False], now.date(), now))
        session.add(
            TopicProgress(user_id=user_id, topic_id="G-A2-01", state="mastered", recent=[], updated_at=now)
        )
        await session.commit()

    response = await client.get("/v1/practice/grammar/topics", headers=headers)

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["level"] == "A2"
    assert [(t["id"], t["state"]) for t in data["topics"]] == [
        ("G-A2-04", "practising"),
        ("G-A2-03", "practising"),
        ("G-A2-02", "new"),
        ("G-A2-01", "mastered"),
        ("G-A1-01", "new"),
    ]
    first = data["topics"][0]
    assert (
        first["name_kk"] == "Тақырып G-A2-04"
        and first["category"] == "Verbs & tenses"
        and first["level"] == "A2"
    )
