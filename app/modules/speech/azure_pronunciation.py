"""Azure pronunciation assessment, unscripted, en-US, over the REST API for short audio.

Gives three of the six speaking skills (docs/assessment-v1.md): pronunciation (mean word accuracy), fluency
and intonation (prosody), each 0–100, as the owner's speaking tool measures them (11 Dec 2026).

That API scores at most 30 s of audio per request (learn.microsoft.com, checked 2026-11-30), so a long answer
is cut at its quietest moment before each 28 s mark and the parts are scored separately. Fluency and prosody
are duration-weighted means over the parts; accuracy is the mean over every kept word. Words that fall inside
a stretch the speech-to-text heard as Kazakh or Russian are left out (the learner was not speaking English),
and a part that is mostly such words is not counted at all. A part without a prosody score leaves intonation
unscored: it is never copied from fluency. Any failure here logs and returns None (the skills are then
`not_scored`) instead of failing the whole report.
"""

import array
import base64
import io
import json
import logging
import wave

import httpx

from app.modules.assessment.ports import Clip, PronunciationResult

logger = logging.getLogger("uyren.pronunciation")

SAMPLE_RATE = 16_000
SAMPLE_BYTES = 2
PART_MAX_S = 28  # under the API's 30 s limit, with room for a cut that lands late
PART_MIN_S = 18  # look for the quietest moment between these two marks
WINDOW_MS = 200
MIN_PART_MS = 1_000
MISPRONOUNCED_BELOW = 60  # Azure's own line for "Mispronunciation"
SKIP_MARGIN_MS = 150  # a word this close to a Kazakh / Russian stretch belongs to it
TICKS_PER_MS = 10_000  # Azure offsets and durations are in 100 ns ticks
FILLERS = frozenset({"uh", "um", "uhm", "umm", "erm", "er", "hmm", "mm", "ah", "eh"})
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


def split_with_offsets(pcm: bytes) -> list[tuple[int, bytes]]:
    """(start in ms, part) of at most PART_MAX_S seconds, cut at quiet moments; tiny leftovers are dropped."""
    samples = array.array("h", pcm[: len(pcm) - len(pcm) % SAMPLE_BYTES])
    parts, start = [], 0
    while len(samples) - start > PART_MAX_S * SAMPLE_RATE:
        cut = _quietest_cut(samples, start)
        parts.append((start, samples[start:cut].tobytes()))
        start = cut
    parts.append((start, samples[start:].tobytes()))
    minimum = MIN_PART_MS * SAMPLE_RATE * SAMPLE_BYTES // 1000
    return [(first * 1000 // SAMPLE_RATE, p) for first, p in parts if len(p) >= minimum]


def split_pcm(pcm: bytes) -> list[bytes]:
    return [part for _, part in split_with_offsets(pcm)]


def _ms(pcm: bytes) -> int:
    return len(pcm) * 1000 // (SAMPLE_RATE * SAMPLE_BYTES)


def _scores(node: dict) -> dict:
    """The detailed format puts scores on the item itself or under `PronunciationAssessment`."""
    nested = node.get("PronunciationAssessment")
    return nested if isinstance(nested, dict) else node


def _inside(ms: float, skip: tuple[tuple[int, int], ...]) -> bool:
    return any(a - SKIP_MARGIN_MS <= ms <= b + SKIP_MARGIN_MS for a, b in skip)


def _part_summary(
    body: dict, offset_ms: int, length_ms: int, skip: tuple[tuple[int, int], ...]
) -> dict | None:
    """One part's kept words and its fluency / prosody, or None when it is silent or mostly not English."""
    if body.get("RecognitionStatus") != "Success" or not body.get("NBest"):
        return None  # silence or nothing recognisable in this part
    best = body["NBest"][0]
    every = best.get("Words") or []
    kept = []
    for w in every:
        scores = _scores(w)
        middle = offset_ms + (w.get("Offset", 0) + w.get("Duration", 0) / 2) / TICKS_PER_MS
        if scores.get("ErrorType") in ("Insertion", "Omission") or _inside(middle, skip):
            continue
        if not isinstance(scores.get("AccuracyScore"), int | float):
            continue  # a word Azure gave no score is left out, never counted as 0
        kept.append(
            {
                "word": w.get("Word", ""),
                "accuracy": scores.get("AccuracyScore", 0),
                "error": scores.get("ErrorType", "None"),
            }
        )
    if not kept or len(kept) * 2 < len(every):
        return None  # this stretch is mostly not English
    scores = _scores(best)
    prosody, fluency = scores.get("ProsodyScore"), scores.get("FluencyScore")
    return {
        "words": kept,
        "fluency": None if fluency is None else float(fluency),
        "prosody": None if prosody is None else float(prosody),
        "ms": max(length_ms, 1),
    }


def summarise(parts: list[dict]) -> PronunciationResult | None:
    """Accuracy over every kept word; fluency and prosody weighted by each part's length."""
    if not parts:
        return None
    words = [w for p in parts for w in p["words"]]
    fluent = [p for p in parts if p["fluency"] is not None]
    fluent_ms = sum(p["ms"] for p in fluent)
    prosodic = [p for p in parts if p["prosody"] is not None]
    prosody_ms = sum(p["ms"] for p in prosodic)
    flagged = [
        w for w in words if w["error"] not in ("None", None) or (w["accuracy"] or 0) < MISPRONOUNCED_BELOW
    ]
    hard = [
        w["word"]
        for w in words
        if (w["accuracy"] or 0) < MISPRONOUNCED_BELOW and w["word"].lower() not in FILLERS
    ]
    return PronunciationResult(
        accuracy=round(sum(w["accuracy"] or 0 for w in words) / len(words)),
        fluency=round(sum(p["fluency"] * p["ms"] for p in fluent) / fluent_ms) if fluent_ms else None,
        prosody=round(sum(p["prosody"] * p["ms"] for p in prosodic) / prosody_ms) if prosody_ms else None,
        words=flagged,
        mispronounced=list(dict.fromkeys(hard)),
    )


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

    async def score(self, clips: list[Clip], level: str) -> PronunciationResult | None:
        try:
            parts = []
            for clip in clips:
                for offset_ms, pcm in split_with_offsets(_pcm(clip.audio)):
                    body = await self._assess(pcm)
                    summary = _part_summary(body, offset_ms, _ms(pcm), clip.skip)
                    if summary is not None:
                        parts.append(summary)
        except (httpx.HTTPError, ValueError, KeyError, TypeError, wave.Error, EOFError) as exc:
            logger.warning("Pronunciation not scored: %s", exc)
            return None
        return summarise(parts)

    async def _assess(self, pcm: bytes) -> dict:
        response = await self._http.post(
            self._url,
            params={"language": "en-US", "format": "detailed", "profanity": "raw"},
            headers=self._headers,
            content=_wav(pcm),
        )
        if response.status_code >= 400:
            raise ValueError(f"azure answered {response.status_code}")
        return response.json()
