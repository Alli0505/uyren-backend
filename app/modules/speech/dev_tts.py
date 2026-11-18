"""Development voices. Azure neural TTS replaces these once a key is configured."""

import asyncio
import shutil
import struct
import tempfile
from pathlib import Path


def silent_wav(seconds: float = 0.2, sample_rate: int = 22050) -> bytes:
    frames = int(seconds * sample_rate)
    data = b"\x00\x00" * frames
    header = struct.pack(
        "<4sI4s4sIHHIIHH4sI",
        b"RIFF",
        36 + len(data),
        b"WAVE",
        b"fmt ",
        16,
        1,
        1,
        sample_rate,
        sample_rate * 2,
        2,
        16,
        b"data",
        len(data),
    )
    return header + data


class SilentTts:
    async def synthesize(self, text: str) -> bytes:
        return silent_wav()


class MacSayTts:
    """Uses macOS `say`, so Dana can be heard in local development. Not available on Linux servers."""

    def __init__(self, voice: str = "Samantha") -> None:
        if shutil.which("say") is None:
            raise RuntimeError("macOS `say` is not available; use tts_provider=silent")
        self._voice = voice

    async def synthesize(self, text: str) -> bytes:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "dana.wav"
            process = await asyncio.create_subprocess_exec(
                "say",
                "-v",
                self._voice,
                "-o",
                str(out),
                "--data-format=LEI16@22050",
                text,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.PIPE,
            )
            try:
                _, stderr = await process.communicate()
            finally:
                if process.returncode is None:  # cancelled or timed out: do not leave `say` running
                    process.kill()
                    await process.wait()
            if process.returncode != 0:
                raise RuntimeError(f"say failed: {stderr.decode(errors='replace')[:200]}")
            return out.read_bytes()
