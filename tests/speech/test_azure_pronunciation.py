"""Azure pronunciation adapter: cutting long answers, weighting parts, and never failing a report."""

import array
import base64
import io
import json
import wave

import httpx

from app.modules.speech.azure_pronunciation import SAMPLE_RATE, AzurePronunciation, split_pcm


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


def _ok(score: float, words=()) -> httpx.Response:
    return httpx.Response(
        200, json={"RecognitionStatus": "Success", "NBest": [{"PronScore": score, "Words": list(words)}]}
    )


async def test_scores_unscripted_and_weights_parts_by_length():
    words = [
        {"Word": "plov", "AccuracyScore": 40, "ErrorType": "Mispronunciation"},
        {"Word": "tea", "AccuracyScore": 95, "ErrorType": "None"},
    ]
    scorer, seen = _azure([_ok(80, words), _ok(40)])

    result = await scorer.score([_wav(_pcm(42, quiet_at=28 - 1))], "A1")

    assert len(seen) == 2
    request = seen[0]
    assert request.url.host == "westeurope.stt.speech.microsoft.com"
    assert request.url.params["language"] == "en-US"
    assert request.headers["Ocp-Apim-Subscription-Key"] == "key"
    assessment = json.loads(base64.b64decode(request.headers["Pronunciation-Assessment"]))
    assert assessment["ReferenceText"] == "" and assessment["GradingSystem"] == "HundredMark"
    # about 27.25 s at 80 and 14.75 s at 40 → mean ≈ 66 → 1.6 of 2.5
    assert result.score == 1.6
    assert result.words == [{"word": "plov", "accuracy": 40, "error": "Mispronunciation"}]


async def test_silence_parts_are_skipped_and_failures_mean_not_scored():
    scorer, _ = _azure([httpx.Response(200, json={"RecognitionStatus": "InitialSilenceTimeout"})])
    assert await scorer.score([_wav(_pcm(10))], "A1") is None

    scorer, _ = _azure([httpx.Response(401)])
    assert await scorer.score([_wav(_pcm(10))], "A1") is None

    scorer, _ = _azure([])
    assert await scorer.score([b"not a wav"], "A1") is None
