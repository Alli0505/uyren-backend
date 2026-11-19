"""Fixed-window counters in Redis, shared by every rate limit (docs/hardening-v1.md, "Rate limits")."""

import ipaddress
import logging
import time
from typing import Any

from redis.exceptions import RedisError

from app.core.errors import AppError

logger = logging.getLogger("uyren.ratelimit")
# What a Redis outage raises. Non-security limits let requests through then (fail open); sign-in codes don't.
REDIS_DOWN = (RedisError, OSError)
_LOG_EVERY_S = 60.0
_last_logged: dict[str, float] = {}

# KEYS[1] = counter; ARGV[1] = window seconds. Returns {count, ttl}; repairs a counter that lost its TTL.
COUNT_SCRIPT = """
local c = redis.call('INCR', KEYS[1])
if c == 1 or redis.call('TTL', KEYS[1]) < 0 then redis.call('EXPIRE', KEYS[1], ARGV[1]) end
return {c, redis.call('TTL', KEYS[1])}
"""
MINUTE_S = 60
HOUR_S = 3600
DAY_S = 24 * HOUR_S
DEFAULT_MESSAGE = "Too many requests. Try again later."


async def count(redis: Any, key: str, window_s: int) -> tuple[int, int]:
    """Counts one hit in the window; returns (hits so far, seconds until the window ends)."""
    hits, ttl = await redis.register_script(COUNT_SCRIPT)(keys=[key], args=[window_s])
    return int(hits), max(int(ttl), 1)


def redis_down(what: str) -> None:
    """Logs a Redis outage seen by `what`, at most once a minute per `what`, with the exception attached."""
    now = time.monotonic()
    if now - _last_logged.get(what, -_LOG_EVERY_S) >= _LOG_EVERY_S:
        _last_logged[what] = now
        logger.warning("Redis unavailable for %s; letting requests through", what, exc_info=True)


async def enforce(
    redis: Any,
    key: str,
    limit: int,
    window_s: int,
    message: str = DEFAULT_MESSAGE,
    fail_open: bool = False,
) -> None:
    """Counts one hit; over `limit` in the window answers `rate_limited` (429) with Retry-After. With
    `fail_open`, a Redis outage lets the request through (logged) instead of failing it."""
    try:
        hits, ttl = await count(redis, key, window_s)
    except REDIS_DOWN:
        if not fail_open:
            raise
        redis_down(key.split(":")[1] if ":" in key else key)
        return
    if hits > limit:
        raise AppError("rate_limited", message, 429, retry_after_s=ttl)


def network_bucket(bucket: str) -> str:
    """The /24 of an IPv4 client bucket; IPv6 buckets are already a /64; anything else is kept as is."""
    if "/" in bucket:
        return bucket
    try:
        address = ipaddress.ip_address(bucket)
    except ValueError:
        return bucket
    prefix = 24 if address.version == 4 else 64
    return str(ipaddress.ip_network(f"{address}/{prefix}", strict=False))


async def refund(redis: Any, key: str) -> None:
    """Gives back one hit counted with `count`/`enforce` (never fails the request)."""
    try:
        await redis.decr(key)
    except REDIS_DOWN:
        redis_down(key.split(":")[1] if ":" in key else key)
