"""A sent answer through the grading worker: transcribed, graded, reported (docs/answers-v1.md)."""

import uuid
from dataclasses import replace

from arq.worker import Retry
from sqlalchemy import select

from app.modules.assessment.models import Mistake
from app.modules.assessment.report import Correction
from app.modules.assessment.stub import StubGrader
from app.modules.library.sync import sync_source
from app.modules.mission.runs import MissionRun, MissionTurn
from app.modules.speech.fake import FakeTranscriber
from app.modules.speech.ports import Transcript, TranscriptionFailed
from app.worker import MAX_TRIES, grade_run
from tests.answers.helpers import learner, send, wav
from tests.assessment.test_worker_and_api import ctx_for
from tests.billing.helpers import grant_plus

ANSWER = "Hello, nice to meet you. I would like plov and green tea. Can I have the bill, please?"


class FailingTranscriber:
    async def transcribe(self, wav: bytes, context: str = "") -> Transcript:
        raise TranscriptionFailed("vendor down")


async def _sent(app, client) -> tuple[uuid.UUID, dict]:
    _, headers = await learner(app, client)
    answer_id = uuid.uuid4()
    assert (await send(client, headers, wav(9), answer_id)).status_code == 202
    return answer_id, headers


async def test_sent_answer_is_transcribed_with_the_task_as_context_then_graded(app, client):
    run_id, headers = await _sent(app, client)
    transcriber = FakeTranscriber(ANSWER)

    status = await grade_run({**ctx_for(app), "transcriber": transcriber}, str(run_id))

    assert status == "done"
    assert "green tea" in transcriber.calls[0]  # the card's wording helps the transcriber
    body = (await client.get(f"/v1/runs/{run_id}/report", headers=headers)).json()["data"]
    report = body["report"]
    assert body["status"] == "done"
    [turn] = report["turns"]
    assert (turn["index"], turn["point_id"], turn["text"], turn["rescue"]) == (1, None, ANSWER, False)
    assert [w["text"] for w in turn["words"]][:3] == ["Hello,", "nice", "to"]
    assert [p["covered"] for p in report["points"]] == [True, True, True]
    assert report["languages"] == {"en": 1.0}
    async with app.state.sessionmaker() as session:
        turn = await session.get(MissionTurn, (await _turn_id(session, run_id)))
        run = await session.get(MissionRun, run_id)
    assert not turn.needs_transcript and turn.text == ANSWER
    assert run.points_covered == ["p1", "p2", "p3"]


async def _turn_id(session, run_id):
    return await session.scalar(select(MissionTurn.id).where(MissionTurn.run_id == run_id))


async def test_mostly_kazakh_answer_is_marked_rescue(app, client):
    run_id, headers = await _sent(app, client)

    class Kazakh:
        async def transcribe(self, wav, context=""):
            return Transcript("Сәлем, мен шай алғым келеді please", {"kk": 0.8, "en": 0.2})

    await grade_run({**ctx_for(app), "transcriber": Kazakh()}, str(run_id))

    report = (await client.get(f"/v1/runs/{run_id}/report", headers=headers)).json()["data"]["report"]
    assert report["turns"][0]["rescue"] is True


async def test_transcription_failure_retries_then_gives_a_partial_report(app, client):
    run_id, headers = await _sent(app, client)
    ctx = {**ctx_for(app), "transcriber": FailingTranscriber()}

    for attempt in range(1, MAX_TRIES):
        try:
            await grade_run({**ctx, "job_try": attempt}, str(run_id))
            raise AssertionError("expected a retry")
        except Retry:
            pass
    status = await grade_run({**ctx, "job_try": MAX_TRIES}, str(run_id))

    assert status == "partial"
    body = (await client.get(f"/v1/runs/{run_id}/report", headers=headers)).json()["data"]
    assert body["status"] == "partial" and body["report"]["total"] is None


async def test_no_transcriber_configured_is_a_retryable_failure(app, client):
    run_id, _ = await _sent(app, client)

    try:
        await grade_run({**ctx_for(app), "transcriber": None}, str(run_id))
        raise AssertionError("expected a retry")
    except Retry:
        pass


class TopicGrader:
    """Stub scores plus one located correction with a grammar topic; remembers the topics it was offered."""

    def __init__(self):
        self.offered = []

    async def grade(self, data):
        self.offered = [t.id for t in data.grammar_topics]
        out = await StubGrader().grade(data)
        fix = Correction(turn=1, start=0, end=5, original="Hello", better="Hi", topic_id="G-A1-01")
        return replace(out, corrections=[fix])


async def test_grader_gets_level_topics_mistakes_keep_the_topic_and_reports_show_history(app, client):
    user_id, headers = await learner(app, client)
    await grant_plus(app, user_id, app.state.clock())
    async with app.state.sessionmaker() as session:
        await sync_source(session, _Topics(), "grammar_topics", app.state.clock())
    grader = TopicGrader()
    runs = []
    for _ in range(2):
        answer_id = uuid.uuid4()
        assert (await send(client, headers, wav(9), answer_id)).status_code == 202
        ctx = {**ctx_for(app, grader=grader), "transcriber": FakeTranscriber(ANSWER)}
        assert await grade_run(ctx, str(answer_id)) == "done"
        runs.append(answer_id)
        app.state.clock.advance(minutes=5)

    assert grader.offered == ["G-A1-01"]  # the B1 topic is above this A1 task
    async with app.state.sessionmaker() as session:
        topics = (await session.scalars(select(Mistake.topic_id))).all()
    assert topics == ["G-A1-01", "G-A1-01"]
    first = (await client.get(f"/v1/runs/{runs[0]}/report", headers=headers)).json()["data"]["report"]
    second = (await client.get(f"/v1/runs/{runs[1]}/report", headers=headers)).json()["data"]["report"]
    assert first["history"] == [] and second["history"] == [first["total"]]
    assert second["word_count"] == 18 and second["corrections"][0]["topic_id"] == "G-A1-01"


class _Topics:
    async def content_version(self):
        return "c1"

    async def pages(self, path, order, page_size=1000):
        yield [
            {"topic_id": "G-A1-01", "level": "A1", "level_ord": 1, "topic_ord": 1, "topic_name_en": "to be"},
            {
                "topic_id": "G-B1-01",
                "level": "B1",
                "level_ord": 3,
                "topic_ord": 1,
                "topic_name_en": "past perfect",
            },
        ]
