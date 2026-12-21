"""Limits on mission sockets and runs (docs/mission-ws-v1.md, "Limits"; docs/hardening-v1.md, H1/H2).

Run caps are checked by the session itself (`RunLimits`). Everything that must hold across API processes —
sockets per learner, concurrent speech streams, connects and runs per hour, the daily audio budget — lives in
Redis (`RedisSessionSlots`, `RedisMissionGuards`). A slot is a sorted-set member that expires on its own, so a
process that dies never leaks one for longer than the longest possible run.

These limits protect capacity and cost, not accounts: a Redis outage lets learners through (fail open, logged
at most once a minute) instead of taking missions down. Sign-in limits stay fail-closed (identity/limits.py).
"""

import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Protocol

from app.core.clock import Clock
from app.core.config import Settings
from app.core.ratelimit import DAY_S, HOUR_S, REDIS_DOWN, count, redis_down
from app.modules.progress.days import local_day

BYTES_PER_AUDIO_S = 16000 * 2  # 16 kHz mono PCM16
SLOT_GRACE_S = 60  # a slot outlives the longest run by this much, then expires by itself

# KEYS[1] = sorted set of slots; ARGV = now, expires_at, member, cap, key ttl. 1 = held, 0 = full.
_TAKE_SLOT = """
redis.call('ZREMRANGEBYSCORE', KEYS[1], '-inf', ARGV[1])
if redis.call('ZSCORE', KEYS[1], ARGV[3]) then return 1 end
if redis.call('ZCARD', KEYS[1]) >= tonumber(ARGV[4]) then return 0 end
redis.call('ZADD', KEYS[1], ARGV[2], ARGV[3])
redis.call('EXPIRE', KEYS[1], ARGV[5])
return 1
"""


@dataclass(frozen=True)
class RunLimits:
    """Per run: turns (3 per point, at most 40), learner audio, wall time, and audio pacing.

    Pacing is cumulative over the run: all audio so far may be at most `max_audio_speed` × the time since the
    socket opened, plus `audio_burst_s`. A learner cannot speak faster than real time and Dana's turns add
    time too, so a real client never gets near it; a jittery network is absorbed by the burst."""

    turns_per_point: int = 3
    max_turns: int = 40
    max_audio_s: float = 600.0
    max_wall_s: float = 900.0
    max_audio_speed: float | None = 1.5  # None = off
    audio_burst_s: float = 8.0

    def turns_for(self, points: int) -> int:
        return min(self.max_turns, self.turns_per_point * max(points, 1))

    def audio_too_fast(self, run_audio_bytes: int, run_elapsed_s: float) -> bool:
        if self.max_audio_speed is None:
            return False
        allowed_s = self.max_audio_speed * run_elapsed_s + self.audio_burst_s
        return run_audio_bytes / BYTES_PER_AUDIO_S > allowed_s


class SessionSlots(Protocol):
    """Mission sockets a learner may hold at once."""

    async def acquire(self, user_id: uuid.UUID, socket_id: str) -> bool: ...
    async def release(self, user_id: uuid.UUID, socket_id: str) -> None: ...


class ActiveSessions:
    """In-process slots, for tests and single-process tools. The API uses `RedisSessionSlots`."""

    def __init__(self, per_user: int = 2) -> None:
        self._per_user = per_user
        self._open: dict[uuid.UUID, set[str]] = {}

    async def acquire(self, user_id: uuid.UUID, socket_id: str) -> bool:
        held = self._open.setdefault(user_id, set())
        if socket_id not in held and len(held) >= self._per_user:
            return False
        held.add(socket_id)
        return True

    async def release(self, user_id: uuid.UUID, socket_id: str) -> None:
        held = self._open.get(user_id, set())
        held.discard(socket_id)
        if not held:
            self._open.pop(user_id, None)


class _RedisSlots:
    def __init__(self, redis: Any, clock: Clock, hold_s: float) -> None:
        self._redis = redis
        self._clock = clock
        self._hold_s = hold_s

    async def take(self, key: str, member: str, cap: int) -> bool:
        now = self._clock().timestamp()
        try:
            script = self._redis.register_script(_TAKE_SLOT)
            taken = await script(
                keys=[key], args=[now, now + self._hold_s, member, cap, int(self._hold_s) + 1]
            )
        except REDIS_DOWN:
            redis_down("mission slots")
            return True
        return int(taken) == 1

    async def give_back(self, key: str, member: str) -> None:
        try:
            await self._redis.zrem(key, member)
        except REDIS_DOWN:
            redis_down("mission slots")


class RedisSessionSlots:
    def __init__(self, redis: Any, per_user: int, clock: Clock, hold_s: float) -> None:
        self._slots = _RedisSlots(redis, clock, hold_s)
        self._per_user = per_user

    async def acquire(self, user_id: uuid.UUID, socket_id: str) -> bool:
        return await self._slots.take(f"ws:sockets:{user_id}", socket_id, self._per_user)

    async def release(self, user_id: uuid.UUID, socket_id: str) -> None:
        await self._slots.give_back(f"ws:sockets:{user_id}", socket_id)


class MissionGuards(Protocol):
    async def connect_allowed(self, user_id: uuid.UUID) -> bool: ...
    async def run_allowed(self, user_id: uuid.UUID) -> bool: ...
    async def acquire_stt(self, socket_id: str) -> bool: ...
    async def release_stt(self, socket_id: str) -> None: ...
    async def audio_left_s(self, user_id: uuid.UUID) -> float: ...
    async def add_audio(self, user_id: uuid.UUID, seconds: float) -> None: ...


class OpenGuards:
    """No cross-socket limits (tests and tools)."""

    async def connect_allowed(self, user_id: uuid.UUID) -> bool:
        return True

    async def run_allowed(self, user_id: uuid.UUID) -> bool:
        return True

    async def acquire_stt(self, socket_id: str) -> bool:
        return True

    async def release_stt(self, socket_id: str) -> None:
        return None

    async def audio_left_s(self, user_id: uuid.UUID) -> float:
        return float("inf")

    async def add_audio(self, user_id: uuid.UUID, seconds: float) -> None:
        return None


STT_STREAMS_KEY = "ws:stt_streams"


class RedisMissionGuards:
    """Reads limits from `settings()` on every call, so a changed setting applies at once."""

    def __init__(
        self,
        redis: Any,
        settings: Callable[[], Settings],
        clock: Clock,
        hold_s: float,
        daily_audio_minutes: Callable[[], Awaitable[int | None]] | None = None,
    ) -> None:
        """`daily_audio_minutes`: the remote value (docs/remote-config-v1.md); None means the setting."""
        self._redis = redis
        self._settings = settings
        self._remote_minutes = daily_audio_minutes
        self._clock = clock
        self._slots = _RedisSlots(redis, clock, hold_s)

    async def _within(self, key: str, limit: int) -> bool:
        try:
            hits, _ = await count(self._redis, key, HOUR_S)
        except REDIS_DOWN:
            redis_down("mission limits")
            return True
        return hits <= limit

    async def connect_allowed(self, user_id: uuid.UUID) -> bool:
        limit = self._settings().ws_connects_per_user_per_hour
        return await self._within(f"rl:ws_connect:user:{user_id}", limit)

    async def run_allowed(self, user_id: uuid.UUID) -> bool:
        return await self._within(
            f"rl:mission_run:user:{user_id}", self._settings().mission_runs_per_user_per_hour
        )

    async def acquire_stt(self, socket_id: str) -> bool:
        return await self._slots.take(STT_STREAMS_KEY, socket_id, self._settings().stt_max_streams)

    async def release_stt(self, socket_id: str) -> None:
        await self._slots.give_back(STT_STREAMS_KEY, socket_id)

    def _audio_key(self, user_id: uuid.UUID) -> str:
        return f"audio:day:{user_id}:{local_day(self._clock()).isoformat()}"

    async def audio_left_s(self, user_id: uuid.UUID) -> float:
        try:
            used = float(await self._redis.get(self._audio_key(user_id)) or 0)
        except REDIS_DOWN:
            redis_down("audio budget")
            return float("inf")
        remote = await self._remote_minutes() if self._remote_minutes is not None else None
        minutes = self._settings().daily_audio_minutes if remote is None else remote
        return minutes * 60 - used

    async def add_audio(self, user_id: uuid.UUID, seconds: float) -> None:
        key = self._audio_key(user_id)
        try:
            await self._redis.incrbyfloat(key, seconds)
            await self._redis.expire(key, 2 * DAY_S)
        except REDIS_DOWN:
            redis_down("audio budget")
