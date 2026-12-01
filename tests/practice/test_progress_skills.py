"""Grammar and vocabulary in GET /v1/progress (docs/practice-v1.md)."""

from app.modules.practice.models import LearnerWord, TopicProgress
from tests.practice.helpers import learner_at, seed_topic


async def _seed(app):
    for n in range(3):
        await seed_topic(app, f"G-A1-0{n}", "A1", ord_=n)
    for n in range(4):
        await seed_topic(app, f"G-A2-0{n}", "A2", ord_=n)
    await seed_topic(app, "G-B1-01", "B1")


async def _state(app, user_id, rows):
    now = app.state.clock()
    async with app.state.sessionmaker() as session:
        for topic_id, state in rows:
            session.add(
                TopicProgress(user_id=user_id, topic_id=topic_id, state=state, recent=[], updated_at=now)
            )
        await session.commit()


async def _skills(client, headers, level):
    return (await client.get("/v1/progress", params={"level": level}, headers=headers)).json()["data"][
        "skills"
    ]


async def test_grammar_counts_current_level_only_and_earlier_mastered_apart(app, client, sender):
    await _seed(app)
    user_id, headers = await learner_at(app, client, sender, "A2")
    await _state(app, user_id, [("G-A1-00", "mastered"), ("G-A2-01", "mastered"), ("G-A2-02", "practising")])

    grammar = (await _skills(client, headers, "A2"))["grammar"]

    assert grammar == {"level": "A2", "mastered": 1, "total": 4, "earlier_mastered": 1}


async def test_level_change_recounts_for_the_new_level(app, client, sender):
    await _seed(app)
    user_id, headers = await learner_at(app, client, sender, "A2")
    await _state(app, user_id, [("G-A1-00", "mastered"), ("G-A2-01", "mastered")])

    grammar = (await _skills(client, headers, "B1"))["grammar"]

    assert grammar == {"level": "B1", "mastered": 0, "total": 1, "earlier_mastered": 2}


async def test_vocabulary_seen_used_known(app, client, sender):
    user_id, headers = await learner_at(app, client, sender, "A2")
    now = app.state.clock()
    async with app.state.sessionmaker() as session:
        session.add_all(
            [
                LearnerWord(user_id=user_id, word_id="a", source="report", seen_at=now, next_review_at=now),
                LearnerWord(
                    user_id=user_id,
                    word_id="b",
                    source="report",
                    seen_at=now,
                    used_at=now,
                    next_review_at=now,
                ),
                LearnerWord(
                    user_id=user_id,
                    word_id="c",
                    source="report",
                    seen_at=now,
                    used_at=now,
                    known_at=now,
                    next_review_at=now,
                ),
            ]
        )
        await session.commit()

    assert (await _skills(client, headers, "A2"))["vocabulary"] == {"seen": 3, "used": 2, "known": 1}
