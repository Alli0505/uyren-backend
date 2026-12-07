"""One mission run over one socket: auth, start, then turns of record → transcribe → reply → voice.

Transport-agnostic so it can be tested without a network; `ws.py` adapts it to FastAPI.
"""

import asyncio
import contextlib
import json
import logging
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Protocol

from app.modules.mission.catalog import MissionCatalog, RunRecorder
from app.modules.mission.guards import (
    BYTES_PER_AUDIO_S,
    ActiveSessions,
    MissionGuards,
    OpenGuards,
    RunLimits,
    SessionSlots,
)
from app.modules.mission.ports import ReplyContext, ReplyModel
from app.modules.mission.runs import AccountClosed, TurnRecord
from app.modules.mission.script import PLACEMENT_TASK_ID, MissionScript, covers
from app.modules.speech.audio_store import pcm_to_wav
from app.modules.speech.ports import Stt, SttStream, SttUnavailable, Transcript, Tts

logger = logging.getLogger("uyren.mission")

MAX_TURN_BYTES = 16000 * 2 * 30  # 30 s of 16 kHz mono PCM16
MAX_FRAME_BYTES = 32_000  # 1 s of audio per binary frame
MAX_TEXT_BYTES = 64 * 1024
RESCUE_BELOW_ENGLISH_SHARE = 0.5


class Transport(Protocol):
    async def receive(self) -> str | bytes | None: ...
    async def send_text(self, text: str) -> None: ...
    async def send_bytes(self, data: bytes) -> None: ...
    async def close(self, code: int) -> None: ...


class QuotaGate(Protocol):
    """The free tier's daily mission limit (docs/billing-v1.md): a read-only check at start, and an atomic
    claim of the day's slot at the learner's first turn."""

    async def allows(self, user_id: uuid.UUID, task_id: str) -> bool: ...

    async def claim(self, user_id: uuid.UUID, task_id: str, run_id: uuid.UUID | None) -> bool: ...


class MissionObserver(Protocol):
    """Told what happens on mission sockets, for metrics (app/modules/ops/metrics.py)."""

    def socket_opened(self) -> None: ...
    def socket_closed(self) -> None: ...
    def refused(self, code: str) -> None: ...
    def mission_started(self) -> None: ...
    def mission_finished(self) -> None: ...
    def stt_failed(self) -> None: ...
    def turn_timed(self, stt_ms: int, reply_ms: int, total_ms: int) -> None: ...


class NullObserver:
    def socket_opened(self) -> None:
        pass

    def socket_closed(self) -> None:
        pass

    def refused(self, code: str) -> None:
        pass

    def mission_started(self) -> None:
        pass

    def mission_finished(self) -> None:
        pass

    def stt_failed(self) -> None:
        pass

    def turn_timed(self, stt_ms: int, reply_ms: int, total_ms: int) -> None:
        pass


NULL_OBSERVER = NullObserver()
OPEN_GUARDS = OpenGuards()
__all__ = ["ActiveSessions", "MissionDeps", "MissionSession", "SessionRefused"]


def _run_limit(message: str) -> "SessionRefused":
    return SessionRefused("run_limit", 4429, message)


class SessionRefused(Exception):
    def __init__(self, code: str, close_code: int, message: str = "") -> None:
        super().__init__(message or code)
        self.code = code
        self.close_code = close_code
        self.message = message or code


def _signed_out() -> SessionRefused:
    """The learner deleted their account while connected: same answer as a revoked token at connect."""
    return SessionRefused("token_invalid", 4401, "Sign in again")


def _quota_used(mission: MissionScript | None) -> SessionRefused:
    if mission is not None and mission.task_id == PLACEMENT_TASK_ID:
        return SessionRefused("placement_used", 4409, "Today's level check is used")
    return SessionRefused("quota_exceeded", 4402, "Today's free mission is used")


@dataclass(frozen=True)
class MissionDeps:
    stt: Stt
    reply: ReplyModel
    catalog: MissionCatalog
    recorder: RunRecorder
    tts: Tts
    authorize: Callable[[str], Awaitable[uuid.UUID]]
    limiter: SessionSlots
    quota: QuotaGate | None = None
    observer: MissionObserver = NULL_OBSERVER
    limits: RunLimits = RunLimits()
    guards: MissionGuards = OPEN_GUARDS
    auth_timeout_s: float = 5.0
    idle_timeout_s: float = 120.0
    tts_timeout_s: float = 10.0
    reply_timeout_s: float = 15.0


def _ms(since: float) -> int:
    return round((time.perf_counter() - since) * 1000)


class MissionSession:
    def __init__(self, transport: Transport, deps: MissionDeps) -> None:
        self._t = transport
        self._deps = deps
        self._mission: MissionScript | None = None
        self._run_id: uuid.UUID | None = None
        self._stream: SttStream | None = None
        self._listening = False
        self._turn = 0
        self._turn_bytes = 0
        self._turn_audio = bytearray()
        self._covered: frozenset[str] = frozenset()
        self._user: uuid.UUID | None = None
        # True after the server ended a turn on its own (length cap, speech failure): the learner's
        # own `turn_end` for that turn may still be in flight and is then ignored.
        self._server_ended_turn = False
        self._latest_partial: str | None = None
        self._partial_ready = asyncio.Event()
        self._partial_pump: asyncio.Task[None] | None = None
        self._quota_claimed = False
        self._socket_id = uuid.uuid4().hex
        self._slot_held = False
        self._stt_held = False
        self._turns_started = 0
        self._run_audio_bytes = 0
        self._uncharged_bytes = 0  # audio not yet added to the learner's daily budget
        self._run_started_at = 0.0
        self._pacing_strikes = 0
        self._idle_deadline = 0.0
        self._wall_deadline = 0.0

    async def run(self) -> None:
        self._deps.observer.socket_opened()
        self._run_started_at = time.monotonic()
        self._wall_deadline = self._run_started_at + self._deps.limits.max_wall_s
        try:
            await self._authenticate()
            self._partial_pump = asyncio.create_task(self._pump_partials())
            await self._start()
            await self._loop()
        except SessionRefused as refusal:
            await self._refuse(refusal)
        except Exception:
            logger.exception("Mission session failed")
            await self._refuse(SessionRefused("internal_error", 4500, "Something went wrong"))
        finally:
            if self._partial_pump is not None:
                self._partial_pump.cancel()
            await self._close_stream()
            await self._charge_audio()  # audio of a turn that never finished still counts
            await self._release_slots()
            self._deps.observer.socket_closed()

    async def _release_slots(self) -> None:
        """Each slot on its own: one failing release must not keep the other (both expire by themselves)."""
        if self._stt_held:
            with contextlib.suppress(Exception):
                await self._deps.guards.release_stt(self._socket_id)
        if self._slot_held and self._user is not None:
            with contextlib.suppress(Exception):
                await self._deps.limiter.release(self._user, self._socket_id)

    async def _refuse(self, refusal: SessionRefused) -> None:
        self._deps.observer.refused(refusal.code)
        with contextlib.suppress(Exception):
            await self._send({"type": "error", "code": refusal.code, "message": refusal.message})
            await self._t.close(refusal.close_code)

    async def _authenticate(self) -> None:
        try:
            first = await asyncio.wait_for(self._t.receive(), self._deps.auth_timeout_s)
        except TimeoutError:
            first = None
        message = self._parse(first) if isinstance(first, str) else {}
        if message.get("type") != "auth" or not isinstance(message.get("access_token"), str):
            raise SessionRefused("auth_required", 4401, "Send auth first")
        user = await self._deps.authorize(message["access_token"])
        self._user = user
        if not await self._deps.guards.connect_allowed(user):
            raise SessionRefused("rate_limited", 4429, "Too many mission connections. Try later.")
        if not await self._deps.limiter.acquire(user, self._socket_id):
            raise SessionRefused("too_many_sessions", 4429, "Close your other mission first")
        self._slot_held = True
        self._idle_deadline = time.monotonic() + self._deps.idle_timeout_s

    async def _receive(self) -> str | bytes | None:
        """The next message that counts. Audio frames outside a turn are dropped and, like nothing at all,
        do not keep the socket alive."""
        while True:
            deadline = min(self._idle_deadline, self._wall_deadline)
            try:
                raw = await asyncio.wait_for(self._t.receive(), max(deadline - time.monotonic(), 0))
            except TimeoutError:
                if time.monotonic() >= self._wall_deadline:
                    raise _run_limit("This mission has run too long") from None
                raise SessionRefused("idle_timeout", 4408, "No activity, mission closed") from None
            if isinstance(raw, str) and len(raw) > MAX_TEXT_BYTES:
                raise SessionRefused("bad_message", 4400, "Message too large")
            if isinstance(raw, bytes) and len(raw) > MAX_FRAME_BYTES:
                raise SessionRefused("bad_message", 4400, "Audio frame too large")
            if isinstance(raw, bytes) and not self._listening:
                continue
            self._idle_deadline = time.monotonic() + self._deps.idle_timeout_s
            return raw

    async def _start(self) -> None:
        raw = await self._receive()
        message = self._parse(raw) if isinstance(raw, str) else {}
        ref = str(message.get("mission", ""))[:64] if message.get("type") == "start" else ""
        mission = await self._deps.catalog.get(ref) if ref else None
        if mission is None or not mission.points:
            raise SessionRefused("mission_not_found", 4404, "Unknown mission")
        self._mission = mission
        assert self._user is not None
        if not await self._quota_allows():
            raise _quota_used(self._mission)
        if not await self._deps.guards.run_allowed(self._user):
            raise SessionRefused("rate_limited", 4429, "Too many missions this hour. Try later.")
        try:
            self._run_id = await self._deps.recorder.start(self._user, mission)
        except AccountClosed:
            raise _signed_out() from None
        except Exception:
            logger.exception("Could not record the start of %s; the mission continues", mission.task_id)
        card = mission.card
        await self._send(
            {
                "type": "mission",
                "id": mission.ref,
                "task_id": mission.task_id,
                "title": mission.title,
                "level": mission.level,
                "type_name_kk": mission.type_name_kk,
                "type_name_ru": mission.type_name_ru,
                "instruction_kk": mission.instruction_kk,
                "instruction_ru": mission.instruction_ru,
                "type_name_en": mission.type_name_en,
                "instruction_en": mission.instruction_en,
                "card": {
                    "title": card.title,
                    "situation": card.situation,
                    "lines": list(card.lines),
                    "format": card.format,
                },
                "points": [{"id": p.id, "goal": p.goal} for p in mission.points],
                "next_point": self._next_point_id(),
            }
        )
        self._deps.observer.mission_started()
        await self._send({"type": "dana", "turn": 0, "text": mission.opening, "final": True})
        await self._send_audio(0, mission.opening)

    async def _loop(self) -> None:
        while True:
            raw = await self._receive()
            if raw is None:
                return
            if isinstance(raw, bytes):
                if await self._on_audio(raw):
                    return
                continue
            kind = self._parse(raw).get("type")
            if kind == "turn_start":
                await self._on_turn_start()
            elif kind == "turn_end":
                if self._listening:
                    if await self._end_turn():
                        return
                elif self._server_ended_turn:
                    self._server_ended_turn = False
                else:
                    raise SessionRefused("turn_not_started", 4409, "turn_end without turn_start")
            else:
                raise SessionRefused("bad_message", 4400, f"Unknown message type {kind!r}")

    async def _quota_allows(self) -> bool:
        """The check at start; if it fails the mission goes on, since the first turn's claim is binding."""
        if self._deps.quota is None:
            return True
        assert self._user is not None and self._mission is not None
        try:
            return await self._deps.quota.allows(self._user, self._mission.task_id)
        except Exception:
            logger.exception("Quota check failed at start; the first turn will decide")
            return True

    async def _claim_quota(self) -> None:
        """Counts this mission against today at the first turn. A failing claim ends the mission."""
        if self._deps.quota is None:
            return
        assert self._user is not None and self._mission is not None
        try:
            allowed = await self._deps.quota.claim(self._user, self._mission.task_id, self._run_id)
        except Exception:
            logger.exception("Quota claim failed")
            raise SessionRefused("internal_error", 4500, "Something went wrong") from None
        if not allowed:
            raise _quota_used(self._mission)

    async def _on_turn_start(self) -> None:
        if self._listening:
            return
        await self._check_turn_allowed()
        if not self._quota_claimed:
            self._quota_claimed = True
            await self._claim_quota()
        self._server_ended_turn = False
        if self._stream is None:
            if not self._stt_held:
                if not await self._deps.guards.acquire_stt(self._socket_id):
                    raise SessionRefused(
                        "server_busy", 1013, "Too many learners speaking now. Try again soon."
                    )
                self._stt_held = True
            try:
                self._stream = await self._deps.stt.open(on_partial=self._on_partial)
            except SttUnavailable as exc:
                await self._stt_failed(exc)
                return
        self._listening = True
        self._turns_started += 1
        self._turn_bytes = 0
        self._turn_audio = bytearray()

    async def _check_turn_allowed(self) -> None:
        assert self._mission is not None and self._user is not None
        if self._turns_started >= self._deps.limits.turns_for(len(self._mission.points)):
            raise _run_limit("This mission has had too many turns")
        if await self._deps.guards.audio_left_s(self._user) <= 0:
            raise SessionRefused("daily_audio_limit", 4429, "Today's speaking time is used up")

    async def _on_audio(self, pcm: bytes) -> bool:
        """Returns True when the mission ended because the turn hit its length limit."""
        if not self._listening or self._stream is None:
            return False
        limits = self._deps.limits
        if (self._run_audio_bytes + len(pcm)) / BYTES_PER_AUDIO_S > limits.max_audio_s:
            raise _run_limit("This mission has too much audio")
        if limits.audio_too_fast(self._run_audio_bytes + len(pcm), time.monotonic() - self._run_started_at):
            await self._too_fast()
            return False
        room = MAX_TURN_BYTES - self._turn_bytes
        chunk = pcm[:room]
        self._turn_bytes += len(chunk)
        self._run_audio_bytes += len(chunk)
        self._uncharged_bytes += len(chunk)
        self._turn_audio.extend(chunk)
        try:
            await self._stream.send(chunk)
        except SttUnavailable as exc:
            self._listening = False
            await self._stt_failed(exc)
            return False
        if self._turn_bytes >= MAX_TURN_BYTES:
            self._server_ended_turn = True
            return await self._end_turn()
        return False

    async def _end_turn(self) -> bool:
        """Finishes the learner's turn and answers it. Returns True when the mission is complete."""
        assert self._mission is not None and self._stream is not None
        self._listening = False
        started = time.perf_counter()
        try:
            heard = await self._stream.finalize()
        except SttUnavailable as exc:
            await self._stt_failed(exc)
            return False
        stt_ms = _ms(started)
        self._latest_partial = None
        await self._charge_audio()
        self._turn += 1
        rescue = bool(heard.text) and heard.english_share < RESCUE_BELOW_ENGLISH_SHARE
        asked = self._next_point_id()
        answered = (
            bool(heard.text.strip())
            if self._mission.answer_advances  # placement: any answer moves on
            else not rescue and covers(self._mission, heard)
        )
        just_covered = asked if asked is not None and answered else None
        if just_covered is not None:
            self._covered = self._covered | {just_covered}
        await self._send(
            {
                "type": "heard",
                "turn": self._turn,
                "text": heard.text,
                "languages": heard.languages,
                "rescue": rescue,
                "covered": [p.id for p in self._mission.points if p.id in self._covered],
                "next_point": self._next_point_id(),
            }
        )
        await self._record_turn(asked, heard, rescue, just_covered is not None)
        timing = await self._reply(heard, rescue, just_covered, started)
        await self._send({"type": "timing", "turn": self._turn, "stt_final_ms": stt_ms, **timing})
        self._deps.observer.turn_timed(stt_ms, timing["reply_done_ms"], timing["total_ms"])
        if len(self._covered) == len(self._mission.points):
            covered = [p.id for p in self._mission.points if p.id in self._covered]
            if self._run_id is not None:
                try:
                    await self._deps.recorder.finish(
                        self._run_id, self._turn, covered, len(self._mission.points)
                    )
                except Exception:
                    logger.exception("Could not record the finish of run %s", self._run_id)
            self._deps.observer.mission_finished()
            await self._send(
                {
                    "type": "mission_end",
                    "turns": self._turn,
                    "points_covered": covered,
                    "run_id": str(self._run_id) if self._run_id else None,
                }
            )
            await self._t.close(1000)
            return True
        return False

    async def _too_fast(self) -> None:
        """Audio ahead of the clock: the first time the turn is dropped (the learner may try again), the
        second time the run ends."""
        self._pacing_strikes += 1
        if self._pacing_strikes > 1:
            raise _run_limit("Audio arrives faster than real time")
        self._listening = False
        self._server_ended_turn = True
        self._turn_audio = bytearray()
        await self._charge_audio()
        await self._close_stream()
        await self._send(
            {
                "type": "error",
                "code": "audio_too_fast",
                "message": "Audio came too fast; the turn was dropped",
            }
        )

    async def _charge_audio(self) -> None:
        """Adds the audio received so far to the learner's daily budget; never ends the mission."""
        seconds, self._uncharged_bytes = self._uncharged_bytes / BYTES_PER_AUDIO_S, 0
        if not seconds or self._user is None:
            return
        try:
            await self._deps.guards.add_audio(self._user, seconds)
        except Exception:
            logger.warning("Could not count audio for learner %s", self._user, exc_info=True)

    async def _reply(
        self, heard: Transcript, rescue: bool, just_covered: str | None, started: float
    ) -> dict[str, Any]:
        assert self._mission is not None
        context = ReplyContext(self._mission, self._turn, heard, self._covered, just_covered, rescue)
        shown, spoken, first_ms = "", "", None
        try:
            async with asyncio.timeout(self._deps.reply_timeout_s):
                async for chunk in self._deps.reply.stream_reply(context):
                    first_ms = first_ms if first_ms is not None else _ms(started)
                    shown += chunk.text
                    spoken += chunk.text if chunk.speak else ""
                    await self._send(
                        {"type": "dana", "turn": self._turn, "text": shown.strip(), "final": False}
                    )
        except TimeoutError:
            logger.warning("Reply timed out on turn %s", self._turn)
            shown = shown or "Sorry, let's try that again."
            spoken = spoken or shown
        await self._send({"type": "dana", "turn": self._turn, "text": shown.strip(), "final": True})
        done_ms = _ms(started)
        tts_ms = await self._send_audio(self._turn, spoken.strip(), started)
        return {
            "reply_first_ms": first_ms,
            "reply_done_ms": done_ms,
            "tts_ms": tts_ms,
            "total_ms": _ms(started),
        }

    async def _record_turn(
        self, point_id: str | None, heard: Transcript, rescue: bool, covered: bool
    ) -> None:
        if self._run_id is None:
            return
        pcm, self._turn_audio = bytes(self._turn_audio), bytearray()
        record = TurnRecord(
            index=self._turn,
            point_id=point_id,
            text=heard.text,
            languages=heard.languages,
            rescue=rescue,
            covered=covered,
            duration_ms=len(pcm) * 1000 // (16000 * 2),
        )
        try:
            await self._deps.recorder.turn(self._run_id, record, pcm_to_wav(pcm) if pcm else b"")
        except AccountClosed:
            raise _signed_out() from None
        except Exception:
            logger.exception("Could not record turn %s of run %s", self._turn, self._run_id)

    def _next_point_id(self) -> str | None:
        assert self._mission is not None
        return next((p.id for p in self._mission.points if p.id not in self._covered), None)

    async def _send_audio(self, turn: int, text: str, started: float | None = None) -> int | None:
        if not text:
            return None
        try:
            audio = await asyncio.wait_for(self._deps.tts.synthesize(text), self._deps.tts_timeout_s)
        except Exception:
            logger.exception("TTS failed or timed out for turn %s", turn)
            return None
        tts_ms = _ms(started) if started is not None else None
        await self._send({"type": "dana_audio", "turn": turn, "format": "wav", "bytes": len(audio)})
        await self._t.send_bytes(audio)
        return tts_ms

    def _on_partial(self, text: str) -> None:
        if self._listening:
            self._latest_partial = text
            self._partial_ready.set()

    async def _pump_partials(self) -> None:
        """Sends only the newest partial, so a slow client never builds up a backlog."""
        while True:
            await self._partial_ready.wait()
            self._partial_ready.clear()
            text, self._latest_partial = self._latest_partial, None
            if text is not None and self._listening:
                await self._send({"type": "partial", "text": text})

    async def _stt_failed(self, exc: SttUnavailable) -> None:
        self._listening = False
        self._server_ended_turn = True
        self._deps.observer.stt_failed()
        await self._charge_audio()
        logger.warning("Speech service failed: %s", exc)
        await self._send(
            {
                "type": "error",
                "code": "stt_unavailable",
                "message": "Speech service failed, try the turn again",
            }
        )
        await self._close_stream()

    async def _close_stream(self) -> None:
        stream, self._stream = self._stream, None
        if stream is not None:
            with contextlib.suppress(Exception):
                await stream.close()

    async def _send(self, message: dict[str, Any]) -> None:
        await self._t.send_text(json.dumps(message, ensure_ascii=False))

    @staticmethod
    def _parse(raw: str | bytes | None) -> dict[str, Any]:
        try:
            parsed = json.loads(raw) if isinstance(raw, str) else None
        except json.JSONDecodeError:
            parsed = None
        if not isinstance(parsed, dict):
            raise SessionRefused("bad_message", 4400, "Messages must be JSON objects")
        return parsed
