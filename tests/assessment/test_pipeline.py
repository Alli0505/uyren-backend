import pytest
from sqlalchemy import select

from app.modules.assessment.models import Assessment, Mistake
from app.modules.assessment.pipeline import assess_run, mark_partial, queue_assessment
from app.modules.assessment.ports import GradeOutput, PronunciationResult
from app.modules.assessment.report import Correction
from app.modules.assessment.stub import StubGrader
from tests.assessment.helpers import GOOD, finished_run, signed_in


async def run_pipeline(app, run_id, grader=None, scorer=None):
    async with app.state.sessionmaker() as session:
        await queue_assessment(session, run_id, now=app.state.clock())
        return await assess_run(
            session, run_id, grader or StubGrader(), scorer, app.state.audio_store, now=app.state.clock()
        )


async def stored(app, run_id):
    async with app.state.sessionmaker() as session:
        return await session.scalar(select(Assessment).where(Assessment.run_id == run_id))


async def test_a_finished_run_gets_a_done_report(app, client):
    user_id, _ = await signed_in(client)
    run_id = await finished_run(app, user_id, GOOD)

    report = await run_pipeline(app, run_id)

    assert report.status == "done" and report.grader == "stub-v1" and report.provisional
    assert (
        report.level == "A1"
        and report.total is not None
        and report.band in {"above", "at", "almost", "below"}
    )
    assert [p.covered for p in report.points] == [True, True, True]
    assert [t.text for t in report.turns][0] == "Hello, nice to meet you"
    assert report.languages == {"en": 1.0}
    row = await stored(app, run_id)
    assert row.status == "done" and row.attempts == 1 and row.report["total"] == report.total


async def test_language_share_is_weighted_by_speaking_time(app, client):
    user_id, _ = await signed_in(client)
    run_id = await finished_run(
        app,
        user_id,
        [
            ("Hello there my friend", {"en": 1.0}, False, True, 3000),
            ("мен шай ішемін", {"kk": 1.0}, True, False, 1000),
        ],
    )

    report = await run_pipeline(app, run_id)

    assert report.languages == {"en": 0.75, "kk": 0.25}


async def test_swearing_costs_points_and_the_word_is_never_shown(app, client):
    user_id, _ = await signed_in(client)
    run_id = await finished_run(app, user_id, [("what the fuck is this", {"en": 1.0}, False, True, 2000)])

    report = await run_pipeline(app, run_id)

    assert report.status == "done" and report.deduction == 0.5
    assert report.total == max(0.0, round(report.average - 0.5, 1))
    assert "fuck" not in report.model_dump_json()
    assert report.turns[0].text == "what the f*** is this" and report.turns[0].words[2].swear


async def test_corrections_go_to_the_mistake_bank(app, client):
    class CorrectingGrader:
        name = "test"

        async def grade(self, data):
            base = await StubGrader().grade(data)
            return GradeOutput(
                grader="test",
                areas=base.areas,
                corrections=[
                    Correction(
                        turn=2,
                        original="I want tea",
                        better="I'd like tea, please",
                        why_kk="сыпайы",
                        why_ru="вежливо",
                    )
                ],
                praise_kk="ok",
                praise_ru="ok",
                practise_words=["please"],
            )

    user_id, _ = await signed_in(client)
    run_id = await finished_run(app, user_id, GOOD)

    report = await run_pipeline(app, run_id, grader=CorrectingGrader())

    assert report.practise_words == ["please"]
    async with app.state.sessionmaker() as session:
        mistake = (await session.scalars(select(Mistake))).one()
    assert (mistake.user_id, mistake.turn_index, mistake.better) == (user_id, 2, "I'd like tea, please")


async def test_a_pronunciation_scorer_gets_only_english_turn_audio(app, client):
    seen = {}

    class Scorer:
        async def score(self, clips, level):
            seen["clips"], seen["level"] = len(clips), level
            return PronunciationResult(accuracy=48, fluency=72, prosody=81, mispronounced=["plov"])

    user_id, _ = await signed_in(client)
    run_id = await finished_run(app, user_id, [*GOOD[:2], ("мен білмеймін", {"kk": 1.0}, True, False, 1000)])

    report = await run_pipeline(app, run_id, scorer=Scorer())

    assert seen == {"clips": 2, "level": "A1"}
    scores = {a.id: a.score for a in report.areas}
    assert (scores["pronunciation"], scores["fluency"], scores["intonation"]) == (4.8, 7.2, 8.1)
    assert report.hard_words == ["plov"] and "pronunciation" in report.to_improve


async def test_partial_report_keeps_the_transcript_but_no_scores(app, client):
    user_id, _ = await signed_in(client)
    run_id = await finished_run(app, user_id, GOOD)
    async with app.state.sessionmaker() as session:
        await queue_assessment(session, run_id, now=app.state.clock())
        report = await mark_partial(session, run_id, now=app.state.clock())

    assert report.status == "partial" and report.total is None and len(report.turns) == 3
    assert (await stored(app, run_id)).status == "partial"


async def test_queueing_twice_keeps_one_assessment(app, client):
    user_id, _ = await signed_in(client)
    run_id = await finished_run(app, user_id, GOOD)
    async with app.state.sessionmaker() as session:
        await queue_assessment(session, run_id, now=app.state.clock())
        await queue_assessment(session, run_id, now=app.state.clock())
        rows = (await session.scalars(select(Assessment))).all()

    assert len(rows) == 1 and rows[0].status == "queued"


async def test_an_unknown_run_is_an_error(app):
    import uuid

    async with app.state.sessionmaker() as session:
        with pytest.raises(LookupError):
            await assess_run(
                session, uuid.uuid4(), StubGrader(), None, app.state.audio_store, now=app.state.clock()
            )
