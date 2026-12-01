"""The mixed daily warm-up: fixes, due words, one grammar mini-set (docs/practice-v1.md)."""

from datetime import timedelta

from app.modules.assessment.models import Mistake
from app.modules.placement.service import set_level
from app.modules.practice.mastery import apply_results
from app.modules.practice.models import LearnerWord
from app.modules.practice.sets import WARMUP_SET_SIZE
from tests.practice.helpers import learner_at, mixed_items, seed_topic, seed_words, word_row
from tests.review.helpers import add_mistakes, fresh_headers, graded_run

A2_TOPIC, B1_TOPIC = "G-A2-07", "G-B1-03"


async def _practising(app, user_id, topic_id, results):
    now = app.state.clock()
    async with app.state.sessionmaker() as session:
        row = apply_results(None, user_id, topic_id, results, now.date(), now)
        session.add(row)
        await session.commit()


async def _word_due(app, user_id, word_id="w-tea"):
    now = app.state.clock()
    async with app.state.sessionmaker() as session:
        session.add(
            LearnerWord(
                user_id=user_id,
                word_id=word_id,
                source="report",
                seen_at=now,
                next_review_at=now - timedelta(hours=1),
            )
        )
        await session.commit()


async def _warmup(client, headers):
    return (await client.get("/v1/warmup", headers=headers)).json()["data"]


async def _setup(app, client, sender, level="A2"):
    await seed_topic(app, A2_TOPIC, "A2", mixed_items(A2_TOPIC, 9))
    await seed_topic(app, B1_TOPIC, "B1", mixed_items(B1_TOPIC, 9), ord_=2)
    await seed_words(app, [word_row("w-tea", "tea")])
    return await learner_at(app, client, sender, level)


async def test_warmup_has_fixes_words_and_one_grammar_set(app, client, sender):
    user_id, headers = await _setup(app, client, sender)
    run_id = await graded_run(app, user_id)
    await add_mistakes(app, user_id, run_id, [-1])
    await _word_due(app, user_id)
    await _practising(app, user_id, A2_TOPIC, [True, False])

    data = await _warmup(client, headers)

    assert len(data["items"]) == 1
    assert [w["english"] for w in data["words"]] == ["tea"]
    assert data["grammar"]["topic"]["id"] == A2_TOPIC and len(data["grammar"]["items"]) == WARMUP_SET_SIZE
    assert data["due"] == 3


async def test_same_grammar_set_until_posted_then_none_until_tomorrow(app, client, sender, clock):
    user_id, headers = await _setup(app, client, sender)
    await _practising(app, user_id, A2_TOPIC, [False])

    first = (await _warmup(client, headers))["grammar"]
    again = (await _warmup(client, headers))["grammar"]
    assert again["set_id"] == first["set_id"]

    answers = [{"item_id": i["id"], "lang": "ru", "answer": "baked"} for i in first["items"]]
    posted = await client.post(
        f"/v1/practice/grammar/{first['set_id']}/results", headers=headers, json={"answers": answers}
    )
    assert posted.status_code == 200
    after = await _warmup(client, headers)
    assert after["grammar"] is None and after["due"] == 0

    clock.advance(days=1)
    tomorrow = (await _warmup(client, fresh_headers(app, user_id)))["grammar"]
    assert tomorrow is not None and tomorrow["set_id"] != first["set_id"]


async def test_yesterdays_unposted_set_is_not_served_today(app, client, sender, clock):
    user_id, headers = await _setup(app, client, sender)
    await _practising(app, user_id, A2_TOPIC, [False])
    yesterday = (await _warmup(client, headers))["grammar"]

    clock.advance(days=1)
    today = (await _warmup(client, fresh_headers(app, user_id)))["grammar"]

    assert today["set_id"] != yesterday["set_id"]


async def test_new_level_picks_topics_from_the_new_level(app, client, sender):
    user_id, headers = await _setup(app, client, sender, level="B1")
    await _practising(app, user_id, B1_TOPIC, [False, False])
    await _practising(app, user_id, A2_TOPIC, [True, True, False])
    async with app.state.sessionmaker() as session:
        await set_level(session, user_id, "A2", "chosen", app.state.clock())
        await session.commit()

    grammar = (await _warmup(client, headers))["grammar"]

    assert grammar["topic"]["id"] == A2_TOPIC


async def test_weakest_practising_topic_is_chosen(app, client, sender):
    user_id, headers = await _setup(app, client, sender, level="B1")
    await _practising(app, user_id, A2_TOPIC, [True, True, False])
    await _practising(app, user_id, B1_TOPIC, [False, False, True])

    assert (await _warmup(client, headers))["grammar"]["topic"]["id"] == B1_TOPIC


async def test_newest_fix_topic_when_nothing_is_practised(app, client, sender):
    user_id, headers = await _setup(app, client, sender)
    run_id = await graded_run(app, user_id)
    async with app.state.sessionmaker() as session:
        now = app.state.clock()
        session.add(
            Mistake(
                user_id=user_id,
                run_id=run_id,
                turn_index=1,
                original="a",
                better="b",
                topic_id=A2_TOPIC,
                created_at=now,
                next_review_at=now + timedelta(days=3),
            )
        )
        await session.commit()

    assert (await _warmup(client, headers))["grammar"]["topic"]["id"] == A2_TOPIC


async def test_due_counts_fixes_words_and_open_set(app, client, sender):
    user_id, headers = await _setup(app, client, sender)
    await _word_due(app, user_id)

    data = await _warmup(client, headers)

    assert data["items"] == [] and data["grammar"] is None and data["due"] == 1


async def test_no_topic_means_no_grammar(app, client, sender):
    _, headers = await _setup(app, client, sender)

    assert (await _warmup(client, headers))["grammar"] is None
