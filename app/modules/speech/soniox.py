"""Soniox real-time speech-to-text over one WebSocket per mission run.

Protocol (docs.soniox.com, checked 2026-11-18): key in the `Authorization: Bearer` handshake header,
JSON config as the first text frame, raw PCM as binary frames, `{"type":"finalize"}` ends a turn and is
acknowledged by a final `<fin>` token, an empty text frame ends the stream, `keepalive` while idle.
"""

import asyncio
import contextlib
import json
import logging
import time
from collections.abc import Callable

import websockets

from app.modules.speech.ports import SttUnavailable, Token, Transcript
from app.modules.speech.transcript import build_transcript

logger = logging.getLogger("uyren.stt")

DEFAULT_URL = "wss://stt-rt.soniox.com/transcribe-websocket"
_KEEPALIVE_S = 10
_FINALIZE_TIMEOUT_S = 5


class SonioxStream:
    def __init__(self, ws: websockets.ClientConnection, on_partial: Callable[[str], None]) -> None:
        self._ws = ws
        self._on_partial = on_partial
        self._final: list[Token] = []
        self._fin = asyncio.Event()
        self._error: str | None = None
        self._last_sent = time.monotonic()
        self._reader = asyncio.create_task(self._read())
        self._keepalive = asyncio.create_task(self._keep_alive())

    async def send(self, pcm: bytes) -> None:
        self._raise_if_failed()
        try:
            await self._ws.send(pcm)
        except websockets.ConnectionClosed as exc:
            raise SttUnavailable(self._error or "connection closed") from exc
        self._last_sent = time.monotonic()

    async def finalize(self) -> Transcript:
        self._raise_if_failed()
        self._fin.clear()
        try:
            await self._ws.send(json.dumps({"type": "finalize"}))
            await asyncio.wait_for(self._fin.wait(), _FINALIZE_TIMEOUT_S)
        except (websockets.ConnectionClosed, TimeoutError) as exc:
            raise SttUnavailable(self._error or "no answer from speech service") from exc
        self._raise_if_failed()
        tokens, self._final = self._final, []
        return build_transcript(tokens)

    async def close(self) -> None:
        self._keepalive.cancel()
        try:
            with contextlib.suppress(websockets.ConnectionClosed):
                await self._ws.send("")
            with contextlib.suppress(Exception):
                await asyncio.wait_for(self._reader, 2)
        finally:
            self._reader.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._keepalive
            await self._ws.close()

    async def _read(self) -> None:
        finished = False
        try:
            async for raw in self._ws:
                message = json.loads(raw)
                if "error_code" in message:
                    self._error = f"{message.get('error_type', 'error')}: {message.get('error_message', '')}"
                    logger.warning("Soniox error %s", self._error)
                    return
                self._handle_tokens(message.get("tokens", []))
                if message.get("finished"):
                    finished = True
                    return
        except websockets.ConnectionClosed:
            pass
        except Exception as exc:  # malformed message from the service: fail the stream, not the server
            logger.warning("Bad message from Soniox: %s", exc.__class__.__name__)
            self._error = f"bad message from speech service ({exc.__class__.__name__})"
        finally:
            if not finished:
                self._error = self._error or "speech service closed the stream"
            self._fin.set()

    def _handle_tokens(self, raw_tokens: list[dict]) -> None:
        tokens = [Token(t["text"], t.get("language"), bool(t.get("is_final"))) for t in raw_tokens]
        self._final.extend(t for t in tokens if t.is_final)
        if any(t.text == "<fin>" for t in tokens):
            self._fin.set()
            return
        pending = [t for t in tokens if not t.is_final]
        if tokens:
            self._on_partial(build_transcript([*self._final, *pending]).text)

    async def _keep_alive(self) -> None:
        while True:
            await asyncio.sleep(_KEEPALIVE_S)
            if time.monotonic() - self._last_sent >= _KEEPALIVE_S:
                with contextlib.suppress(websockets.ConnectionClosed):
                    await self._ws.send(json.dumps({"type": "keepalive"}))

    def _raise_if_failed(self) -> None:
        if self._error:
            raise SttUnavailable(self._error)


class SonioxStt:
    def __init__(
        self,
        api_key: str,
        url: str = DEFAULT_URL,
        model: str = "stt-rt-v6",
        language_hints: tuple[str, ...] = ("en", "kk", "ru"),
        connect_timeout_s: float = 5,
    ) -> None:
        self._api_key = api_key
        self._url = url
        self._model = model
        self._hints = language_hints
        self._connect_timeout_s = connect_timeout_s

    async def open(self, on_partial: Callable[[str], None]) -> SonioxStream:
        try:
            ws = await websockets.connect(
                self._url,
                additional_headers={"Authorization": f"Bearer {self._api_key}"},
                open_timeout=self._connect_timeout_s,
                max_size=2**20,
            )
        except (OSError, TimeoutError, websockets.InvalidHandshake) as exc:
            raise SttUnavailable(f"cannot reach speech service: {exc.__class__.__name__}") from exc
        config = {
            "model": self._model,
            "audio_format": "pcm_s16le",
            "sample_rate": 16000,
            "num_channels": 1,
            "language_hints": list(self._hints),
            "enable_language_identification": True,
        }
        try:
            await ws.send(json.dumps(config))
        except websockets.ConnectionClosed as exc:
            await ws.close()
            raise SttUnavailable("speech service closed during setup") from exc
        return SonioxStream(ws, on_partial)
