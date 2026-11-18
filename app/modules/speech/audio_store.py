"""Where turn recordings live: a local folder in development, S3-compatible storage in Kazakhstan later."""

import asyncio
import contextlib
import io
import shutil
import uuid
import wave
from pathlib import Path
from typing import Protocol

SAMPLE_RATE = 16_000


def pcm_to_wav(pcm: bytes, sample_rate: int = SAMPLE_RATE) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sample_rate)
        w.writeframes(pcm)
    return buffer.getvalue()


class AudioStore(Protocol):
    async def save_turn(self, run_id: uuid.UUID, index: int, wav: bytes) -> str: ...
    async def read(self, key: str) -> bytes: ...
    async def delete_run(self, run_id: uuid.UUID) -> None: ...


class LocalAudioStore:
    def __init__(self, root: Path) -> None:
        self._root = root.resolve()

    def _path(self, key: str) -> Path:
        path = (self._root / key).resolve()
        if key.startswith("/") or not path.is_relative_to(self._root):
            raise ValueError("audio key outside the store")
        return path

    async def save_turn(self, run_id: uuid.UUID, index: int, wav: bytes) -> str:
        key = f"runs/{run_id}/turn-{index:02d}.wav"
        path = self._path(key)
        await asyncio.to_thread(path.parent.mkdir, parents=True, exist_ok=True)
        await asyncio.to_thread(path.write_bytes, wav)
        return key

    async def read(self, key: str) -> bytes:
        return await asyncio.to_thread(self._path(key).read_bytes)

    async def delete_run(self, run_id: uuid.UUID) -> None:
        """A run without recordings is fine; any other failure raises, so the purge is retried."""
        await asyncio.to_thread(_remove_tree, self._path(f"runs/{run_id}"))


def _remove_tree(path: Path) -> None:
    with contextlib.suppress(FileNotFoundError):
        shutil.rmtree(path)
