"""Checks that an uploaded answer is the WAV the app records: PCM 16-bit, 16 kHz, mono.
See docs/answers-v1.md."""

import io
import wave
from dataclasses import dataclass

SAMPLE_RATE = 16_000
SAMPLE_BYTES = 2
CHANNELS = 1
HEADER_ALLOWANCE = 4096  # RIFF header plus optional chunks (LIST, fact) some recorders add
ANSWER_MIN_S = 3  # a hard floor; shorter than half the task's minimum only earns a warning in the app
AUTOSTOP_GRACE_S = 30  # tilmate: the app stops recording at the task's speak_max_s + 30 s
LENGTH_SLACK_S = 1  # a recorder's stop or an AAC decode may run a little past the auto-stop


class NotAnswerWav(ValueError):
    """Not a readable 16 kHz mono PCM16 WAV."""


@dataclass(frozen=True)
class WavInfo:
    duration_ms: int


def max_seconds(speak_max_s: int) -> int:
    return speak_max_s + AUTOSTOP_GRACE_S


def max_wav_bytes(max_s: int) -> int:
    return (max_s + LENGTH_SLACK_S) * SAMPLE_RATE * SAMPLE_BYTES * CHANNELS + HEADER_ALLOWANCE


def inspect_wav(data: bytes) -> WavInfo:
    """The answer's real length, from the samples actually present (not from what the header claims)."""
    try:
        with wave.open(io.BytesIO(data), "rb") as w:
            if (w.getnchannels(), w.getsampwidth(), w.getframerate()) != (
                CHANNELS,
                SAMPLE_BYTES,
                SAMPLE_RATE,
            ):
                raise NotAnswerWav("expected PCM 16-bit, 16 kHz, mono")
            frames = len(w.readframes(w.getnframes())) // (SAMPLE_BYTES * CHANNELS)
    except (wave.Error, EOFError) as exc:
        raise NotAnswerWav(str(exc)) from exc
    return WavInfo(duration_ms=frames * 1000 // SAMPLE_RATE)
