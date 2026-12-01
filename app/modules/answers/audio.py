"""Turns an uploaded answer into the 16 kHz mono 16-bit WAV that speech services read.

The app records AAC in `.m4a` (about 0.5 MB a minute, tilmate's recommendation); the server converts it with
ffmpeg, as `ffmpeg -i in.m4a -ac 1 -ar 16000 -sample_fmt s16 out.wav`. The input is untrusted: ffmpeg runs
with local files only (no network protocols), a fixed demuxer, a length cap, a time limit and a cap on how
many run at once per process.
"""

import asyncio
import contextlib
import logging
import shutil
import tempfile
from pathlib import Path

from app.modules.answers.wav import LENGTH_SLACK_S

logger = logging.getLogger("uyren.answers")

WAV_TYPES = frozenset({"audio/wav", "audio/x-wav", "audio/wave", "audio/vnd.wave"})
# Content type → the ffmpeg demuxer it must be read with (never guessed from the bytes).
COMPRESSED_TYPES = {"audio/mp4": "mov", "audio/m4a": "mov", "audio/x-m4a": "mov", "audio/aac": "aac"}
COMPRESSED_BYTES_PER_S = 24_000  # 192 kbit/s: far above the 48–64 kbit/s the app records at
COMPRESSED_HEADER_ALLOWANCE = 64 * 1024
CONVERT_TIMEOUT_S = 30
MAX_CONCURRENT = 4


class NotAnswerAudio(ValueError):
    """The upload could not be read as audio of the declared type."""


class AudioToolMissing(RuntimeError):
    """ffmpeg is not installed: compressed uploads cannot be read."""


def media_type(content_type: str) -> str:
    return content_type.split(";", 1)[0].strip().lower()


def max_compressed_bytes(max_s: int) -> int:
    return max_s * COMPRESSED_BYTES_PER_S + COMPRESSED_HEADER_ALLOWANCE


class Transcoder:
    def __init__(self, ffmpeg: str | None = None, max_concurrent: int = MAX_CONCURRENT) -> None:
        self._ffmpeg = ffmpeg or shutil.which("ffmpeg")
        self._slots = asyncio.Semaphore(max_concurrent)
        if self._ffmpeg is None:
            logger.warning("ffmpeg not found: .m4a answers will be refused (audio_unavailable)")

    async def to_wav(self, data: bytes, kind: str, max_s: int) -> bytes:
        demuxer = COMPRESSED_TYPES.get(kind)
        if demuxer is None:
            raise NotAnswerAudio(f"unsupported type {kind}")
        if self._ffmpeg is None:
            raise AudioToolMissing("ffmpeg is not installed")
        async with self._slots:
            with tempfile.TemporaryDirectory(prefix="uyren-answer-") as folder:
                source, target = Path(folder) / "in", Path(folder) / "out.wav"
                await asyncio.to_thread(source.write_bytes, data)
                await self._run(demuxer, source, target, max_s)
                try:
                    return await asyncio.to_thread(target.read_bytes)
                except FileNotFoundError:
                    raise NotAnswerAudio("no audio in the recording") from None

    async def _run(self, demuxer: str, source: Path, target: Path, max_s: int) -> None:
        # Cut past the limit plus its slack, so the length check after conversion still sees "too long".
        args = [
            *("-nostdin", "-hide_banner", "-loglevel", "error", "-threads", "1"),
            *("-protocol_whitelist", "file", "-f", demuxer, "-i", str(source)),
            *("-vn", "-t", str(max_s + LENGTH_SLACK_S + 1), "-ac", "1", "-ar", "16000", "-sample_fmt", "s16"),
            *("-f", "wav", "-y", str(target)),
        ]
        process = await asyncio.create_subprocess_exec(
            str(self._ffmpeg), *args, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE
        )
        try:
            _, stderr = await asyncio.wait_for(process.communicate(), CONVERT_TIMEOUT_S)
        except TimeoutError:
            raise NotAnswerAudio("conversion took too long") from None
        finally:  # timed out, or the request was cancelled: never leave ffmpeg running
            if process.returncode is None:
                with contextlib.suppress(ProcessLookupError):
                    process.kill()
                await process.wait()
        if process.returncode != 0:
            logger.info("ffmpeg refused an answer: %s", stderr.decode(errors="replace")[:300])
            raise NotAnswerAudio("could not read the recording")
