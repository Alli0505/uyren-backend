"""Azure pronunciation adapter: cutting long answers, weighting parts, and never failing a report."""

import array
import base64
import io
import json
import wave

import httpx

from app.modules.assessment.ports import Clip
from app.modules.speech.azure_pronunciation import (
    SAMPLE_RATE,
    AzurePronunciation,
    split_pcm,
    split_with_offsets,
)


def _pcm(seconds: float, loud: int = 3000, quiet_at: float | None = None) -> bytes:
    samples = array.array("h", [loud if i % 2 else -loud for i in range(int(seconds * SAMPLE_RATE))])
    if quiet_at is not None:
        start = int(quiet_at * SAMPLE_RATE)
        samples[start : start + SAMPLE_RATE // 2] = array.array("h", [0] * (SAMPLE_RATE // 2))
    return samples.tobytes()


def _wav(pcm: bytes) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SAMPLE_RATE)
        w.writeframes(pcm)
    return buffer.getvalue()


def _seconds(part: bytes) -> float:
    return len(part) / 2 / SAMPLE_RATE


def test_short_answers_are_one_part_and_long_ones_are_cut_at_the_quiet_moment():
    assert [_seconds(p) for p in split_pcm(_pcm(20))] == [20]

    parts = split_pcm(_pcm(50, quiet_at=22))

    assert len(parts) == 2 and 22 <= _seconds(parts[0]) <= 22.5
    assert all(_seconds(p) <= 28 for p in parts) and abs(sum(map(_seconds, parts)) - 50) < 0.01


def test_tiny_leftovers_are_dropped():
    assert split_pcm(_pcm(0.5)) == []


def _azure(responses: list) -> tuple[AzurePronunciation, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return responses.pop(0)

    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return AzurePronunciation(http, "key", "westeurope"), seen


def _ok(fluency: float, words=(), prosody: float | None = 70, nested: bool = False) -> httpx.Response:
    """A detailed answer; scores flat on the item (REST short audio) or under `PronunciationAssessment`."""
    scores = {"FluencyScore": fluency, **({} if prosody is None else {"ProsodyScore": prosody})}
    best = {"PronunciationAssessment": scores} if nested else dict(scores)
    best["Words"] = list(words)
    return httpx.Response(200, json={"RecognitionStatus": "Success", "NBest": [best]})


def _word(word: str, accuracy: float, at_ms: int, error: str = "None", nested: bool = False) -> dict:
    scores = {"AccuracyScore": accuracy, "ErrorType": error}
    timing = {"Offset": at_ms * 10_000, "Duration": 3_000_000}
    return {"Word": word, **timing, **({"PronunciationAssessment": scores} if nested else scores)}


def test_parts_know_where_they_start():
    parts = split_with_offsets(_pcm(50, quiet_at=22))
    assert parts[0][0] == 0 and 22_000 <= parts[1][0] <= 22_500


async def test_scores_unscripted_and_gives_accuracy_fluency_and_prosody():
    words = [
        _word("plov", 40, 500, "Mispronunciation"),
        _word("tea", 95, 1500),
        _word("um", 30, 2500),
    ]
    scorer, seen = _azure([_ok(80, words, prosody=90), _ok(40, [_word("bill", 85, 400)], prosody=50)])

    result = await scorer.score([Clip(_wav(_pcm(42, quiet_at=28 - 1)))], "A1")

    assert len(seen) == 2
    request = seen[0]
    assert request.url.host == "westeurope.stt.speech.microsoft.com"
    assert request.url.params["language"] == "en-US" and request.url.params["profanity"] == "raw"
    assert request.headers["Ocp-Apim-Subscription-Key"] == "key"
    assessment = json.loads(base64.b64decode(request.headers["Pronunciation-Assessment"]))
    assert assessment["ReferenceText"] == "" and assessment["GradingSystem"] == "HundredMark"
    assert assessment["EnableProsodyAssessment"] == "True"
    # accuracy: mean of every kept word (40, 95, 30, 85); fluency and prosody weighted by part length
    # (about 27.25 s and 14.75 s)
    assert result.accuracy == 62
    assert result.fluency == 66 and result.prosody == 76
    assert [w["word"] for w in result.words] == ["plov", "um"]
    assert result.mispronounced == ["plov"]  # a filler is never a word to practise


async def test_scores_nested_under_pronunciation_assessment_are_read_too():
    scorer, _ = _azure([_ok(70, [_word("hello", 88, 300, nested=True)], prosody=60, nested=True)])
    result = await scorer.score([Clip(_wav(_pcm(5)))], "A1")
    assert (result.accuracy, result.fluency, result.prosody) == (88, 70, 60)


async def test_kazakh_and_russian_stretches_are_left_out():
    words = [_word("I", 90, 200), _word("want", 90, 600), _word("шай", 10, 1500), _word("please", 80, 3000)]
    scorer, _ = _azure([_ok(70, words)])

    result = await scorer.score([Clip(_wav(_pcm(5)), skip=((1400, 1900),))], "A1")

    assert result.accuracy == 87 and result.mispronounced == []


async def test_a_part_that_is_mostly_not_english_does_not_count():
    words = [_word("a", 20, 200), _word("b", 20, 600), _word("c", 20, 1000), _word("ok", 90, 3000)]
    scorer, _ = _azure([_ok(30, words)])
    assert await scorer.score([Clip(_wav(_pcm(5)), skip=((0, 1200),))], "A1") is None


async def test_without_a_prosody_score_intonation_is_not_scored_rather_than_copied():
    scorer, _ = _azure([_ok(70, [_word("hello", 88, 300)], prosody=None)])
    result = await scorer.score([Clip(_wav(_pcm(5)))], "A1")
    assert result.fluency == 70 and result.prosody is None


async def test_silence_parts_are_skipped_and_failures_mean_not_scored():
    scorer, _ = _azure([httpx.Response(200, json={"RecognitionStatus": "InitialSilenceTimeout"})])
    assert await scorer.score([Clip(_wav(_pcm(10)))], "A1") is None

    scorer, _ = _azure([httpx.Response(401)])
    assert await scorer.score([Clip(_wav(_pcm(10)))], "A1") is None

    scorer, _ = _azure([])
    assert await scorer.score([Clip(b"not a wav")], "A1") is None


async def test_a_word_or_part_without_a_score_is_left_out_not_counted_as_zero():
    unscored = {"Word": "uh", "Offset": 0, "Duration": 1000}
    body = {"RecognitionStatus": "Success", "NBest": [{"Words": [unscored, _word("tea", 90, 900)]}]}
    scorer, _ = _azure([httpx.Response(200, json=body)])

    result = await scorer.score([Clip(_wav(_pcm(5)))], "A1")

    assert result.accuracy == 90 and result.fluency is None and result.prosody is None
