"""The learner's word list (docs/practice-v1.md)."""

from datetime import timedelta

from sqlalchemy import select

from app.modules.assessment.report import Report
from app.modules.mission.runs import MissionRun
from app.modules.practice.models import LearnerWord
from app.modules.practice.words import collect_from_report, due_words, mark_used, review_word, word_card
from tests.assessment.helpers import GOOD, finished_run
from tests.practice.helpers import learner_at, seed_words, word_row


def _report(practise=(), pronounced=()):
    return Report(
        status="done",
        grader="test",
        level="A2",
        practise_words=list(practise),
        pronunciation_words=[{"word": w, "accuracy": 50, "error": "Mispronunciation"} for w in pronounced],
    )


async def _collect(app, user_id, report):
    run_id = await finished_run(app, user_id, GOOD)
    async with app.state.sessionmaker() as session:
        run = await session.get(MissionRun, run_id)
        await collect_from_report(session, run, report, app.state.clock())
        await session.commit()
    return run_id


async def _words(app, user_id):
    async with app.state.sessionmaker() as session:
        return (await session.scalars(select(LearnerWord).where(LearnerWord.user_id == user_id))).all()


async def test_report_words_join_the_list_once_preferring_the_task_theme(app, client, sender):
    await seed_words(
        app,
        [
            word_row("w-menu-other", "menu", theme="Technology & communication"),
            word_row("w-menu-cafe", "menu", theme="Food & drink"),  # the task's theme
            word_row("w-tea", "tea"),
        ],
    )
    user_id, _ = await learner_at(app, client, sender, "A2")

    await _collect(app, user_id, _report(practise=["Menu", "tea"], pronounced=["menu"]))
    await _collect(app, user_id, _report(practise=["menu"]))

    words = await _words(app, user_id)
    assert sorted(w.word_id for w in words) == ["w-menu-cafe", "w-tea"]
    assert all(w.source == "report" and w.step == 0 for w in words)
    assert all(w.next_review_at == app.state.clock() + timedelta(days=1) for w in words)


async def test_unmatched_and_non_quizzable_words_are_skipped(app, client, sender):
    await seed_words(app, [word_row("w-is", "is", quizzable=False)])
    user_id, _ = await learner_at(app, client, sender, "A2")

    await _collect(app, user_id, _report(practise=["is", "flibbertigibbet"]))

    assert await _words(app, user_id) == []


async def test_transcript_marks_used_including_simple_forms(app, client, sender):
    await seed_words(
        app, [word_row("w-veg", "vegetarian"), word_row("w-order", "order"), word_row("w-ice", "ice cream")]
    )
    user_id, _ = await learner_at(app, client, sender, "A2")
    await _collect(app, user_id, _report(practise=["vegetarian", "order", "ice cream"]))

    async with app.state.sessionmaker() as session:
        await mark_used(
            session, user_id, "We are vegetarians. I ordered Ice-cream? no, ice  cream.", app.state.clock()
        )
        await session.commit()

    used = {w.word_id: w.used_at for w in await _words(app, user_id)}
    assert used["w-veg"] is not None and used["w-order"] is not None and used["w-ice"] is not None


async def test_card_has_meaning_and_four_choices_with_the_answer(app, client, sender):
    row = word_row("w-tea", "tea")
    card = word_card(LearnerWord(word_id="w-tea"), row)

    assert card["english"] == "tea" and card["meaning_ru"] == "ru:tea" and card["meaning_kk"] == "kk:tea"
    assert sorted(card["choices"]) == sorted(["tea", "churn", "lock", "shove"])


async def test_review_moves_steps_and_last_right_marks_known(app, client, sender, clock):
    await seed_words(app, [word_row("w-tea", "tea")])
    user_id, _ = await learner_at(app, client, sender, "A2")
    await _collect(app, user_id, _report(practise=["tea"]))
    (word,) = await _words(app, user_id)

    for _ in range(4):  # steps 0, 1, 2, then «right» at the last step
        clock.advance(days=30)
        async with app.state.sessionmaker() as session:
            due = await due_words(session, user_id, clock())
            assert [d["id"] for d in due] == [str(word.id)]
            await review_word(session, user_id, word.id, "right", clock())

    (word,) = await _words(app, user_id)
    assert word.known_at is not None and word.step == 3
    async with app.state.sessionmaker() as session:
        assert await due_words(session, user_id, clock() + timedelta(days=99)) == []


async def test_not_due_word_is_409(app, client, sender):
    await seed_words(app, [word_row("w-tea", "tea")])
    user_id, headers = await learner_at(app, client, sender, "A2")
    await _collect(app, user_id, _report(practise=["tea"]))
    (word,) = await _words(app, user_id)

    response = await client.post(f"/v1/words/{word.id}/review", headers=headers, json={"result": "right"})

    assert response.status_code == 409 and response.json()["error"]["code"] == "not_due"


async def test_again_brings_the_word_back_tomorrow(app, client, sender, clock):
    await seed_words(app, [word_row("w-tea", "tea")])
    user_id, _ = await learner_at(app, client, sender, "A2")
    await _collect(app, user_id, _report(practise=["tea"]))
    (word,) = await _words(app, user_id)
    clock.advance(days=2)  # (past the access token's life: the service is called directly)

    async with app.state.sessionmaker() as session:
        item = await review_word(session, user_id, word.id, "again", clock())

    assert item == {"id": str(word.id), "step": 0, "known": False}
    (word,) = await _words(app, user_id)
    assert word.step == 0 and word.next_review_at == clock() + timedelta(days=1)


async def test_graded_answer_fills_the_list(app, client, sender):
    from dataclasses import replace

    from app.modules.assessment.pipeline import assess_run, queue_assessment
    from app.modules.assessment.stub import StubGrader

    await seed_words(app, [word_row("w-tea", "tea")])
    user_id, _ = await learner_at(app, client, sender, "A2")

    class WordGrader:
        async def grade(self, data):
            return replace(await StubGrader().grade(data), practise_words=["tea"])

    run_id = await finished_run(app, user_id, GOOD)
    async with app.state.sessionmaker() as session:
        await queue_assessment(session, run_id, now=app.state.clock())
        await assess_run(session, run_id, WordGrader(), None, app.state.audio_store, now=app.state.clock())

    assert [w.word_id for w in await _words(app, user_id)] == ["w-tea"]


async def test_a_word_added_by_a_report_is_not_used_by_that_same_answer(app, client, sender):
    from dataclasses import replace

    from app.modules.assessment.pipeline import assess_run, queue_assessment
    from app.modules.assessment.stub import StubGrader

    await seed_words(app, [word_row("w-tea", "tea"), word_row("w-bill", "bill")])
    user_id, _ = await learner_at(app, client, sender, "A2")

    class FlaggingGrader:  # flags words the learner said in this very answer
        async def grade(self, data):
            return replace(await StubGrader().grade(data), practise_words=["tea"])

    async def answer():
        run_id = await finished_run(app, user_id, GOOD)  # GOOD says "green tea" and "the bill"
        async with app.state.sessionmaker() as session:
            await queue_assessment(session, run_id, now=app.state.clock())
            await assess_run(
                session, run_id, FlaggingGrader(), None, app.state.audio_store, now=app.state.clock()
            )

    await answer()
    (word,) = await _words(app, user_id)
    assert word.word_id == "w-tea" and word.used_at is None  # the answer that added it does not count

    app.state.clock.advance(minutes=5)
    await answer()
    (word,) = await _words(app, user_id)
    assert word.used_at is not None  # the next answer that says it does


async def test_practice_trouble_never_fails_the_report(app, client, sender, monkeypatch):
    from app.modules.assessment import pipeline
    from app.modules.assessment.models import Assessment
    from app.modules.assessment.stub import StubGrader

    async def broken(*args, **kwargs):
        raise RuntimeError("word list down")

    monkeypatch.setattr(pipeline, "collect_from_report", broken)
    user_id, _ = await learner_at(app, client, sender, "A2")
    run_id = await finished_run(app, user_id, GOOD)
    async with app.state.sessionmaker() as session:
        await pipeline.queue_assessment(session, run_id, now=app.state.clock())
        await pipeline.assess_run(
            session, run_id, StubGrader(), None, app.state.audio_store, now=app.state.clock()
        )
        status = await session.scalar(select(Assessment.status).where(Assessment.run_id == run_id))

    assert status == "done"
