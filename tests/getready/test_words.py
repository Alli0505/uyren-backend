import uuid

from app.modules.content.models import TilmateTask
from app.modules.getready.words import MAX_WORDS, ReadyWord, pick_words
from app.modules.practice.models import LearnerWord
from tests.content.fixtures import task
from tests.practice.helpers import learner_at, seed_words, word_row


def _task(task_id="S-A2-PL-01", level="A2", **extra) -> TilmateTask:
    payload = task(task_id, level=level, **extra)
    return TilmateTask(
        id=task_id,
        level=level,
        type=payload["type"],
        type_ord=payload["type_ord"],
        theme=payload["theme"],
        title=payload["title_en"],
        status="published",
        payload=payload,
        source_version="v1",
    )


def core(word_id: str, english: str, level: str = "A2", **extra) -> dict:
    return word_row(word_id, english, level=level, core=True, **extra)


async def _pick(app, user_id, t: TilmateTask | None = None) -> list[ReadyWord]:
    async with app.state.sessionmaker() as session:
        return await pick_words(session, t or _task(), user_id)


async def _know(app, user_id, word_ids):
    now = app.state.clock()
    async with app.state.sessionmaker() as session:
        for word_id in word_ids:
            session.add(
                LearnerWord(
                    user_id=user_id,
                    word_id=word_id,
                    source="report",
                    seen_at=now,
                    known_at=now,
                    next_review_at=now,
                )
            )
        await session.commit()


async def test_card_words_come_first_in_card_order(app, client):
    user_id, _ = await learner_at(app, client)
    await seed_words(
        app,
        [
            word_row("w-bill", "bill"),
            word_row("w-tea", "tea"),
            word_row("w-hello", "hello"),
            core("w-menu", "menu"),
        ],
    )
    picked = await _pick(app, user_id)
    # situation, then card lines, then points: "tea" is on the card, "hello" and "bill" in the points.
    assert [w.id for w in picked] == ["w-tea", "w-hello", "w-bill", "w-menu"]
    assert picked[0] == ReadyWord("w-tea", "tea", "kk:tea", "ru:tea")


async def test_card_words_match_through_case_punctuation_and_plurals(app, client):
    user_id, _ = await learner_at(app, client)
    await seed_words(
        app, [word_row("w-dish", "dish"), word_row("w-drink", "drink"), word_row("w-order", "order")]
    )
    t = _task(points_en=["try ordering food"])
    picked = await _pick(app, user_id, t)
    # "MAIN DISHES:" and "DRINKS:" on the card; "ordering" in the points.
    assert [w.id for w in picked] == ["w-dish", "w-drink", "w-order"]


async def test_fills_core_then_quizzable_then_level_below(app, client):
    user_id, _ = await learner_at(app, client)
    await seed_words(
        app,
        [
            word_row("w-tea", "tea"),
            core("c1", "alpha"),
            core("c2", "beta"),
            word_row("q1", "gamma"),
            word_row("q2", "delta"),
            word_row("nq", "zeta", quizzable=False),
            core("nqc", "theta", quizzable=False),
            core("a1", "eins", level="A1"),
            core("a2", "zwei", level="A1"),
            core("a3", "drei", level="A1"),
            core("a4", "vier", level="A1"),
            core("a5", "funf", level="A1"),
            core("a6", "sechs", level="A1"),
            core("a7", "sieben", level="A1"),
        ],
    )
    picked = [w.id for w in await _pick(app, user_id)]
    assert MAX_WORDS == 10
    assert len(picked) == MAX_WORDS
    assert picked[0] == "w-tea"
    assert set(picked[1:3]) == {"c1", "c2"}
    assert set(picked[3:5]) == {"q1", "q2"}
    below = [i for i, w in enumerate(picked) if w.startswith("a")]
    assert below and below == list(range(below[0], len(picked)))  # the level below comes last


async def test_other_themes_and_retired_words_are_ignored(app, client):
    user_id, _ = await learner_at(app, client)
    await seed_words(app, [core("c1", "alpha"), core("sp", "ball", theme="Sport"), core("old", "omega")])
    async with app.state.sessionmaker() as session:
        from app.modules.library.models import LibraryItem

        item = await session.get(LibraryItem, ("vocab_words", "old"))
        item.retired_at = app.state.clock()
        await session.commit()
    assert [w.id for w in await _pick(app, user_id)] == ["c1"]


async def test_order_is_stable_per_task(app, client):
    user_id, _ = await learner_at(app, client)
    await seed_words(app, [core(f"c{i:02}", f"word{chr(97 + i)}x") for i in range(20)])
    first = [w.id for w in await _pick(app, user_id)]
    assert first == [w.id for w in await _pick(app, user_id)]
    other = [w.id for w in await _pick(app, user_id, _task("S-A2-PL-02"))]
    assert other != first


async def test_known_words_are_skipped_until_none_left(app, client):
    user_id, _ = await learner_at(app, client)
    await seed_words(app, [core(f"c{i:02}", f"word{chr(97 + i)}x") for i in range(14)])
    before = [w.id for w in await _pick(app, user_id)]
    await _know(app, user_id, before[:2])
    after = [w.id for w in await _pick(app, user_id)]
    assert len(after) == MAX_WORDS and not set(before[:2]) & set(after)
    await _know(app, user_id, after)
    last = [w.id for w in await _pick(app, user_id)]
    assert len(last) == 2  # 14 words, 12 known
    await _know(app, user_id, last)
    assert await _pick(app, user_id) == []


async def test_a1_has_no_level_below(app, client):
    user_id, _ = await learner_at(app, client)
    await seed_words(app, [core("a1", "alpha", level="A1")])
    assert [w.id for w in await _pick(app, user_id, _task("S-A1-PL-09", level="A1"))] == ["a1"]


async def test_another_learners_known_words_do_not_count(app, client):
    user_id, _ = await learner_at(app, client)
    await seed_words(app, [core("c1", "alpha")])
    other = uuid.uuid4()
    assert [w.id for w in await _pick(app, other)] == ["c1"]
    assert [w.id for w in await _pick(app, user_id)] == ["c1"]


async def test_one_word_shows_once_whatever_its_form_or_sense(app, client):
    user_id, _ = await learner_at(app, client)
    await seed_words(
        app,
        [
            core("f1", "friends"),
            core("f2", "friend"),
            core("l1", "light", sense_note="not heavy"),
            core("l2", "Light", sense_note="lamp"),
            core("c1", "alpha"),
        ],
    )
    picked = [w.english.lower() for w in await _pick(app, user_id)]
    assert sorted(picked) == ["alpha", "friend", "light"] or sorted(picked) == ["alpha", "friends", "light"]


def test_word_forms_share_a_stem():
    from app.modules.practice.words import stems

    pairs = [
        ("PLACES,", "place"),
        ("plates", "plate"),
        ("timetables", "timetable"),
        ("dancing", "dance"),
        ("glasses", "glass"),
        ("boxes", "box"),
        ("buses", "bus"),
        ("dishes", "dish"),
        ("drinks", "drink"),
        ("ordering", "order"),
    ]
    for card, word in pairs:
        assert stems(card) == stems(word), (card, word)
    assert stems("glass") == ["glass"] and stems("bus") == ["bus"]


async def test_card_plural_of_an_e_word_comes_first(app, client):
    user_id, _ = await learner_at(app, client)
    await seed_words(app, [core("c1", "alpha"), word_row("pl", "place")])
    t = _task(points_en=["name two places"])
    assert [w.id for w in await _pick(app, user_id, t)][0] == "pl"
