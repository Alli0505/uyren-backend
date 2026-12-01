"""Azure pronunciation assessment, unscripted, en-US, over the REST API for short audio.

That API scores at most 30 s of audio per request (learn.microsoft.com, checked 2026-11-30), so a long answer
is cut at its quietest moment before each 28 s mark and the parts are scored separately; the answer's score is
the duration-weighted mean. Pronunciation is optional in a report: any failure here logs and returns None (the
area is then `not_scored`) instead of failing the whole report.
"""

import array
import base64
import io
import json
import logging
import wave

import httpx

from app.modules.assessment.ports import PronunciationResult
from app.modules.assessment.report import AREA_MAX

logger = logging.getLogger("uyren.pronunciation")

SAMPLE_RATE = 16_000
SAMPLE_BYTES = 2
PART_MAX_S = 28  # under the API's 30 s limit, with room for a cut that lands late
PART_MIN_S = 18  # look for the quietest moment between these two marks
WINDOW_MS = 200
MIN_PART_MS = 1_000
MISPRONOUNCED_BELOW = 60
CONTENT_TYPE = "audio/wav; codecs=audio/pcm; samplerate=16000"
ASSESSMENT = {
    "ReferenceText": "",  # unscripted
    "GradingSystem": "HundredMark",
    "Granularity": "Word",
    "Dimension": "Comprehensive",
    "EnableProsodyAssessment": "True",
}


def _pcm(wav_bytes: bytes) -> bytes:
    with wave.open(io.BytesIO(wav_bytes), "rb") as w:
        return w.readframes(w.getnframes())


def _wav(pcm: bytes) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(SAMPLE_BYTES)
        w.setframerate(SAMPLE_RATE)
        w.writeframes(pcm)
    return buffer.getvalue()


def _energy(samples: array.array, start: int, end: int) -> int:
    return sum(abs(s) for s in samples[start:end])


def _quietest_cut(samples: array.array, start: int) -> int:
    """The sample index of the quietest window between PART_MIN_S and PART_MAX_S after `start`."""
    window = SAMPLE_RATE * WINDOW_MS // 1000
    lo, hi = start + PART_MIN_S * SAMPLE_RATE, start + PART_MAX_S * SAMPLE_RATE - window
    best = min(range(lo, hi + 1, window), key=lambda i: _energy(samples, i, i + window))
    return best + window // 2


def split_pcm(pcm: bytes) -> list[bytes]:
    """Parts of at most PART_MAX_S seconds, cut at quiet moments; tiny leftovers are dropped."""
    samples = array.array("h", pcm[: len(pcm) - len(pcm) % SAMPLE_BYTES])
    parts, start = [], 0
    while len(samples) - start > PART_MAX_S * SAMPLE_RATE:
        cut = _quietest_cut(samples, start)
        parts.append(samples[start:cut].tobytes())
        start = cut
    parts.append(samples[start:].tobytes())
    return [p for p in parts if len(p) >= MIN_PART_MS * SAMPLE_RATE * SAMPLE_BYTES // 1000]


class AzurePronunciation:
    def __init__(self, http: httpx.AsyncClient, key: str, region: str) -> None:
        self._http = http
        self._url = (
            f"https://{region}.stt.speech.microsoft.com/speech/recognition/conversation/cognitiveservices/v1"
        )
        self._headers = {
            "Ocp-Apim-Subscription-Key": key,
            "Content-Type": CONTENT_TYPE,
            "Accept": "application/json",
            "Pronunciation-Assessment": base64.b64encode(json.dumps(ASSESSMENT).encode()).decode(),
        }

    async def score(self, english_turn_audio: list[bytes], level: str) -> PronunciationResult | None:
        try:
            parts = [part for clip in english_turn_audio for part in split_pcm(_pcm(clip))]
            scored = [r for r in [await self._score_part(p) for p in parts] if r is not None]
        except (httpx.HTTPError, ValueError, KeyError, TypeError, wave.Error, EOFError) as exc:
            logger.warning("Pronunciation not scored: %s", exc)
            return None
        if not scored:
            return None
        total_ms = sum(ms for _, ms, _ in scored)
        mean = sum(score * ms for score, ms, _ in scored) / total_ms
        words = [w for _, _, part_words in scored for w in part_words]
        return PronunciationResult(score=round(mean / 100 * AREA_MAX, 1), words=words)

    async def _score_part(self, pcm: bytes) -> tuple[float, int, list[dict]] | None:
        response = await self._http.post(
            self._url,
            params={"language": "en-US", "format": "detailed"},
            headers=self._headers,
            content=_wav(pcm),
        )
        if response.status_code >= 400:
            raise ValueError(f"azure answered {response.status_code}")
        body = response.json()
        if body.get("RecognitionStatus") != "Success" or not body.get("NBest"):
            return None  # silence or nothing recognisable in this part
        best = body["NBest"][0]
        words = [
            {"word": w["Word"], "accuracy": w.get("AccuracyScore"), "error": w.get("ErrorType")}
            for w in best.get("Words", [])
            if w.get("ErrorType", "None") != "None" or (w.get("AccuracyScore") or 100) < MISPRONOUNCED_BELOW
        ]
        return float(best["PronScore"]), len(pcm) * 1000 // (SAMPLE_RATE * SAMPLE_BYTES), words
