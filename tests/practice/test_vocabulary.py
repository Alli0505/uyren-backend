"""Vocabulary practice: a card session of due, seen and new words (docs/practice-v1.md)."""

from datetime import timedelta

from sqlalchemy import select

from app.modules.practice.models import LearnerWord
from app.modules.practice.words import add_word
from tests.practice.helpers import learner_at, seed_words, word_row

URL = "/v1/practice/vocabulary"


def _word(word_id, english, level="A2", **extra):
    wrong = [f"{english}-x", f"{english}-y", f"{english}-z"]
    return word_row(word_id, english, level=level, ru_to_en_wrong=wrong, ru_to_en_pool=wrong, **extra)


async def _listed(app, user_id, word_id, due_in_days, known=False, step=0):
    """Puts a word on the learner's list, due that many days from now."""
    now = app.state.clock()
    async with app.state.sessionmaker() as session:
        await add_word(session, user_id, word_id, "report", now, now + timedelta(days=due_in_days))
        row = await session.scalar(
            select(LearnerWord).where(LearnerWord.user_id == user_id, LearnerWord.word_id == word_id)
        )
        row.step = step
        row.known_at = now if known else None
        await session.commit()
        return row.id


async def _rows(app, user_id):
    async with app.state.sessionmaker() as session:
        rows = await session.scalars(select(LearnerWord).where(LearnerWord.user_id == user_id))
        return {row.word_id: row for row in rows.all()}


async def _session(client, headers, limit=None):
    response = await client.get(URL if limit is None else f"{URL}?limit={limit}", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()["data"]


async def test_due_words_come_first_then_new_words_of_the_level_then_seen(app, client):
    await seed_words(
        app,
        [
            _word("w-due-late", "tea"),
            _word("w-due-early", "plov"),
            _word("w-seen", "bread"),
            _word("w-known", "milk"),
            _word("w-new-core", "soup", core=True),
            _word("w-new", "rice", core=False),
            _word("w-other-level", "entreaty", level="C1"),
            _word("w-not-quizzable", "is", quizzable=False),
        ],
    )
    user_id, headers = await learner_at(app, client, "A2")
    await _listed(app, user_id, "w-seen", due_in_days=5)
    await _listed(app, user_id, "w-due-late", due_in_days=-1)
    await _listed(app, user_id, "w-due-early", due_in_days=-3)
    await _listed(app, user_id, "w-known", due_in_days=-9, known=True)

    data = await _session(client, headers)

    assert [(w["id"], w["status"]) for w in data["words"]] == [
        ("w-due-early", "due"),
        ("w-due-late", "due"),
        ("w-new-core", "new"),
        ("w-new", "new"),
        ("w-seen", "seen"),
    ]
    assert data["level"] == "A2"
    assert data["counts"] == {"due": 2, "learned": 1, "total": 4, "new_available": 2}
    assert (await _session(client, headers, limit=3))["words"][-1]["id"] == "w-new-core"


async def test_practise_more_brings_new_words_before_words_already_practised(app, client):
    # Review finding: a session took every listed word first, due or not, so «Practise more» dealt the
    # same not-yet-due words again and new words of the level never came.
    await seed_words(app, [_word(f"w-seen-{i}", f"seen{i}") for i in range(3)] + [_word("w-new", "rice")])
    user_id, headers = await learner_at(app, client, "A2")
    for i in range(3):
        await _listed(app, user_id, f"w-seen-{i}", due_in_days=i + 1)

    data = await _session(client, headers, limit=2)

    assert [(w["id"], w["status"]) for w in data["words"]] == [("w-new", "new"), ("w-seen-0", "seen")]


async def test_a_card_has_both_meanings_and_three_distractors(app, client):
    await seed_words(app, [_word("w-tea", "tea", sense_note="a hot drink")])
    _, headers = await learner_at(app, client, "A2")

    (card,) = (await _session(client, headers))["words"]

    assert card == {
        "id": "w-tea",
        "english": "tea",
        "meaning_kk": "kk:tea",
        "meaning_ru": "ru:tea",
        "example_en": None,  # tilmate's words carry no example sentence
        "note_en": "a hot drink",
        "distractors": ["tea-x", "tea-y", "tea-z"],
        "status": "new",
    }


async def test_distractors_are_distinct_of_the_same_level_and_never_a_synonym(app, client):
    pool = ["Tea", "chai", "coffee", "juice", "coffee", "entreaty", "water"]
    await seed_words(
        app,
        [
            word_row("w-tea", "tea", ru_to_en_wrong=pool[:3], ru_to_en_pool=pool, kk_to_en_wrong=None),
            # The same meaning in Russian: a synonym of the answer, never offered as a wrong option.
            word_row("w-chai", "chai", russian_plain="ru:tea", quizzable=False),
            word_row("w-coffee", "coffee", quizzable=False),
            word_row("w-water", "water", quizzable=False),
            word_row("w-juice", "juice", level="B2", quizzable=False),
            word_row("w-entreaty", "entreaty", level="C1", quizzable=False),
        ],
    )
    _, headers = await learner_at(app, client, "A2")

    (card,) = (await _session(client, headers))["words"]

    # Same-level words first (coffee, water), then the pool's order (juice before entreaty).
    assert card["distractors"] == ["coffee", "water", "juice"]


async def test_one_english_word_appears_once_in_a_session(app, client):
    await seed_words(
        app, [_word("w-light-1", "light"), _word("w-light-2", "lights"), _word("w-dark", "dark")]
    )
    _, headers = await learner_at(app, client, "A2")

    words = (await _session(client, headers))["words"]

    assert len(words) == 2 and {w["english"] for w in words} >= {"dark"}


async def test_the_limit_is_one_to_twenty(app, client):
    _, headers = await learner_at(app, client, "A2")

    assert (await client.get(f"{URL}?limit=0", headers=headers)).status_code == 422
    assert (await client.get(f"{URL}?limit=21", headers=headers)).status_code == 422
    assert (await client.get(URL)).status_code == 401
    assert (await _session(client, headers, limit=20))["words"] == []


async def _post(client, headers, *answers):
    body = {"answers": [{"id": word_id, "result": result} for word_id, result in answers]}
    return await client.post(f"{URL}/results", json=body, headers=headers)


async def test_results_move_due_words_like_a_review_and_add_new_ones(app, client):
    await seed_words(
        app,
        [_word(f"w-{n}", n) for n in ("due", "again", "seen", "slip", "new", "known")]
        + [_word("w-not-quizzable", "is", quizzable=False)],
    )
    user_id, headers = await learner_at(app, client, "A2")
    await _listed(app, user_id, "w-due", due_in_days=-1, step=1)
    await _listed(app, user_id, "w-again", due_in_days=-1, step=2)
    await _listed(app, user_id, "w-seen", due_in_days=4, step=1)
    await _listed(app, user_id, "w-slip", due_in_days=4, step=2)
    await _listed(app, user_id, "w-known", due_in_days=-9, known=True, step=3)
    now = app.state.clock()

    response = await _post(
        client,
        headers,
        ("w-due", "right"),
        ("w-again", "again"),
        ("w-seen", "right"),
        ("w-slip", "again"),
        ("w-new", "right"),
        ("w-known", "again"),
        ("w-nowhere", "right"),
        ("w-not-quizzable", "right"),
    )

    assert response.status_code == 200, response.text
    rows = await _rows(app, user_id)
    # Due: the same steps as the warm-up review (right at step 1 → 7 days, step 2; again → tomorrow, step 0).
    assert (rows["w-due"].step, rows["w-due"].next_review_at) == (2, now + timedelta(days=7))
    assert (rows["w-again"].step, rows["w-again"].next_review_at) == (0, now + timedelta(days=1))
    # Not due yet: a right answer early changes nothing; a slip brings the word back tomorrow.
    assert (rows["w-seen"].step, rows["w-seen"].next_review_at) == (1, now + timedelta(days=4))
    assert (rows["w-slip"].step, rows["w-slip"].next_review_at) == (0, now + timedelta(days=1))
    # New: joins the list, first review tomorrow.
    new = rows["w-new"]
    assert (new.source, new.step, new.next_review_at) == ("practice", 0, now + timedelta(days=1))
    assert rows["w-known"].known_at is not None and rows["w-known"].step == 3  # a known word stays known
    assert "w-nowhere" not in rows and "w-not-quizzable" not in rows
    data = response.json()["data"]
    assert [i["id"] for i in data["items"]] == ["w-due", "w-again", "w-seen", "w-slip", "w-new", "w-known"]
    assert data["items"][0] == {
        "id": "w-due",
        "step": 2,
        "known": False,
        "next_review_at": (now + timedelta(days=7)).isoformat(),
    }
    assert data["counts"] == {"due": 0, "learned": 1, "total": 6, "new_available": 0}


async def test_the_last_right_answer_on_a_due_word_makes_it_learned(app, client):
    await seed_words(app, [_word("w-tea", "tea")])
    user_id, headers = await learner_at(app, client, "A2")
    await _listed(app, user_id, "w-tea", due_in_days=-1, step=3)

    data = (await _post(client, headers, ("w-tea", "right"))).json()["data"]
    again = (await _post(client, headers, ("w-tea", "right"))).json()["data"]  # a resend changes nothing

    assert data["items"][0]["known"] is True and data["counts"]["learned"] == 1
    assert again["items"] == data["items"] and again["counts"] == data["counts"]


async def test_results_are_checked(app, client):
    _, headers = await learner_at(app, client, "A2")

    assert (await _post(client, headers, ("w-tea", "maybe"))).status_code == 422
    assert (await _post(client, headers, *[(f"w-{n}", "right") for n in range(21)])).status_code == 422
    assert (await client.post(f"{URL}/results", json={"answers": []})).status_code == 401
    empty = await _post(client, headers)
    assert empty.status_code == 200 and empty.json()["data"]["items"] == []
