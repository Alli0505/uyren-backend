"""Soniox async (file) transcription for sent answers: upload → create → poll → transcript → clean up.

Protocol (docs.soniox.com, checked 2026-11-30): `Authorization: Bearer`, `POST /v1/files` (multipart field
`file`), `POST /v1/transcriptions` with `file_id`, `GET /v1/transcriptions/{id}` until `completed` or `error`,
`GET /v1/transcriptions/{id}/transcript` → tokens (`text`, `start_ms`, `end_ms`, `language`, `confidence`).
Files and transcriptions are deleted afterwards: the vendor keeps them 30 days otherwise.
"""

import asyncio
import logging
import time

import httpx

from app.modules.speech.ports import Token, Transcript, TranscriptionFailed
from app.modules.speech.transcript import build_transcript

logger = logging.getLogger("uyren.stt")

DEFAULT_BASE_URL = "https://api.soniox.com"
DEFAULT_MODEL = "stt-async-v6"
LANGUAGE_HINTS = ["en", "kk", "ru"]
MAX_CONTEXT_CHARS = 4000  # well under the vendor's 8,000-token context limit
DONE, FAILED = "completed", "error"


class SonioxTranscriber:
    def __init__(
        self,
        http: httpx.AsyncClient,
        api_key: str,
        base_url: str = DEFAULT_BASE_URL,
        model: str = DEFAULT_MODEL,
        poll_s: float = 1.0,
        timeout_s: float = 120.0,
    ) -> None:
        self._http = http
        self._headers = {"Authorization": f"Bearer {api_key}"}
        self._base = base_url.rstrip("/")
        self._model = model
        self._poll_s = poll_s
        self._timeout_s = timeout_s

    async def transcribe(self, wav: bytes, context: str = "") -> Transcript:
        file_id = transcription_id = None
        try:
            file_id = (
                await self._call("POST", "/v1/files", files={"file": ("answer.wav", wav, "audio/wav")})
            )["id"]
            body = {
                "model": self._model,
                "file_id": file_id,
                "language_hints": LANGUAGE_HINTS,
                "enable_language_identification": True,
            }
            if context.strip():
                body["context"] = context.strip()[:MAX_CONTEXT_CHARS]
            transcription_id = (await self._call("POST", "/v1/transcriptions", json=body))["id"]
            await self._wait(transcription_id)
            result = await self._call("GET", f"/v1/transcriptions/{transcription_id}/transcript")
        finally:
            await self._clean_up(file_id, transcription_id)
        tokens = [
            Token(
                t.get("text", ""),
                t.get("language"),
                True,
                start_ms=t.get("start_ms"),
                end_ms=t.get("end_ms"),
                confidence=t.get("confidence"),
            )
            for t in result.get("tokens", [])
        ]
        return build_transcript(tokens)

    async def _wait(self, transcription_id: str) -> None:
        deadline = time.monotonic() + self._timeout_s
        while True:
            job = await self._call("GET", f"/v1/transcriptions/{transcription_id}")
            if job.get("status") == DONE:
                return
            if job.get("status") == FAILED:
                raise TranscriptionFailed(f"soniox: {job.get('error_type')}: {job.get('error_message')}")
            if time.monotonic() >= deadline:
                raise TranscriptionFailed("soniox: no transcript in time")
            await asyncio.sleep(self._poll_s)

    async def _call(self, method: str, path: str, **kwargs) -> dict:
        try:
            response = await self._http.request(method, self._base + path, headers=self._headers, **kwargs)
        except httpx.HTTPError as exc:
            raise TranscriptionFailed(f"soniox: {type(exc).__name__}") from exc
        if response.status_code >= 400:
            raise TranscriptionFailed(
                f"soniox: {method} {path.split('/')[2]} answered {response.status_code}"
            )
        return response.json() if response.content else {}

    async def _clean_up(self, file_id: str | None, transcription_id: str | None) -> None:
        """Best effort: the learner's voice should not stay with the vendor, but a failed delete must not fail
        grading (the vendor removes both after 30 days anyway)."""
        for path in (
            f"/v1/transcriptions/{transcription_id}" if transcription_id else None,
            f"/v1/files/{file_id}" if file_id else None,
        ):
            if path is None:
                continue
            try:
                await self._call("DELETE", path)
            except TranscriptionFailed as exc:
                logger.warning("Could not delete %s at Soniox: %s", path.split("/")[2], exc)
