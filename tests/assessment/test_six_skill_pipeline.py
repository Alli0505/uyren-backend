"""The whole six-skill flow of the owner's speaking tool, through the real pipeline (11 Dec 2026)."""

from sqlalchemy import select, update

from app.modules.assessment.pipeline import assess_run, queue_assessment
from app.modules.assessment.ports import GradeOutput, PronunciationResult
from app.modules.assessment.report import Area
from app.modules.mission.runs import MissionTurn
from app.modules.speech.ports import Transcript, Word
from tests.assessment.helpers import finished_run, signed_in

TEXT = "I want шай please and fucking hurry"
WORDS = (
    Word("I", 0, 300, "en", 0.99),
    Word("want", 400, 700, "en", 0.99),
    Word("шай", 800, 1200, "ru", 0.95),  # the service says Russian; the grader says Kazakh
    Word("please", 1300, 1700, "en", 0.98),
    Word("and", 1800, 2000, "en", 0.98),
    Word("fucking", 2100, 2500, "en", 0.97),
    Word("hurry", 5000, 5400, "en", 0.96),  # after a 2.5 s pause
)


class Timed:
    async def transcribe(self, wav: bytes, context: str = "") -> Transcript:
        return Transcript(TEXT, {"en": 0.86, "ru": 0.14}, WORDS)


class Azure:
    def __init__(self) -> None:
        self.skips: list = []

    async def score(self, clips, level):
        self.skips = [clip.skip for clip in clips]
        return PronunciationResult(accuracy=80, fluency=70, prosody=75, mispronounced=["hurry"])


class Haiku:
    name = "claude:test"

    def __init__(self) -> None:
        self.seen = None

    async def grade(self, data) -> GradeOutput:
        self.seen = data
        areas = [Area(id="cover", score=9.0), Area(id="grammar", score=6.5), Area(id="vocabulary", score=7.5)]
        return GradeOutput(
            self.name,
            areas,
            [],
            "Жақсы",
            "Хорошо",
            [],
            praise_en="Good",
            language_labels={2: "kk"},
        )


async def _sent_answer(app, client):
    user_id, _ = await signed_in(client)
    run_id = await finished_run(app, user_id, [("", {}, False, False, 6000)])
    async with app.state.sessionmaker() as session:
        await session.execute(
            update(MissionTurn)
            .where(MissionTurn.run_id == run_id)
            .values(point_id=None, needs_transcript=True)
        )
        await session.commit()
        await queue_assessment(session, run_id, now=app.state.clock())
    return run_id


async def test_a_sent_answer_is_graded_on_six_skills_as_the_tool_does(app, client):
    run_id = await _sent_answer(app, client)
    azure, haiku = Azure(), Haiku()

    async with app.state.sessionmaker() as session:
        report = await assess_run(
            session, run_id, haiku, azure, app.state.audio_store, app.state.clock(), transcriber=Timed()
        )
        stored = await session.scalar(select(MissionTurn.words).where(MissionTurn.run_id == run_id))

    # The timings are kept, and Azure leaves out the stretch heard as not English.
    assert [w["text"] for w in stored] == [w.text for w in WORDS] and stored[2]["conf"] == 0.95
    assert azure.skips == [((800, 1200),)]
    # The grader saw the tagged words, the swear candidate and the measured numbers.
    assert [c.index for c in haiku.seen.swear_candidates] == [5]
    assert haiku.seen.facts.long_pauses[0].seconds == 2.5
    # Six skills: Azure's three, the grader's three.
    scores = {a.id: a.score for a in report.areas}
    assert scores == {
        "pronunciation": 8.0,
        "intonation": 7.5,
        "cover": 9.0,
        "fluency": 7.0,
        "grammar": 6.5,
        "vocabulary": 7.5,
    }
    # Average 7.58 → 7.6, minus 0.5 for one obscene word.
    assert (report.average, report.deduction, report.total, report.band) == (7.6, 0.5, 7.1, "almost")
    assert [(s.severity, s.points) for s in report.swears] == [("obscene", 0.5)]
    # The three weakest (a tie at 7.5 goes to vocabulary before intonation) are to improve.
    assert report.to_improve == ["grammar", "fluency", "vocabulary"]
    assert report.nicely_done == ["cover", "pronunciation", "intonation"]
    # The words as the report shows them: Kazakh by the grader, the swear word masked, pauses measured.
    turn = report.turns[0]
    assert turn.text == "I want шай please and f****** hurry"
    assert [(w.text, w.lang) for w in turn.words][2] == ("шай", "kk")
    assert turn.words[5].swear and turn.words[5].text == "f******"
    facts = report.facts
    assert (facts.seconds, facts.english_words, facts.english_share) == (5.4, 6, 86)
    assert facts.wpm == 72  # 6 English words over 5.0 s of English speech
    assert report.hard_words == ["hurry"]
    # A skill's short note is the text of the box it sits in.
    grammar = next(a for a in report.areas if a.id == "grammar")
    assert grammar.note_en == grammar.texts["en"].improve
    cover = next(a for a in report.areas if a.id == "cover")
    assert cover.note_en == cover.texts["en"].praise
    assert "fucking" not in report.model_dump_json()


async def test_a_doubtful_hearing_of_a_swear_word_costs_nothing_but_is_still_hidden(app, client):
    run_id = await _sent_answer(app, client)

    class Unsure(Timed):
        async def transcribe(self, wav, context=""):
            words = tuple(
                w if w.text != "fucking" else Word("fucking", 2100, 2500, "en", 0.55) for w in WORDS
            )
            return Transcript(TEXT, {"en": 0.86, "ru": 0.14}, words)

    async with app.state.sessionmaker() as session:
        report = await assess_run(
            session, run_id, Haiku(), Azure(), app.state.audio_store, app.state.clock(), transcriber=Unsure()
        )

    assert report.deduction == 0.0 and report.total == report.average and report.swears == []
    assert "fucking" not in report.model_dump_json()
