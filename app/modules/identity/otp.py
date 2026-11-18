"""One-time codes in Redis: hashed, single use, with cooldown, attempt and hourly limits.

Every read-modify-write runs as one Lua script, so parallel requests cannot get extra guesses,
redeem a code twice, or leave a counter without an expiry.
"""

import hashlib
import hmac
import logging
import secrets

from redis.asyncio import Redis

from app.core.config import Settings
from app.core.errors import AppError
from app.modules.identity.sender import OtpSender

logger = logging.getLogger("uyren.otp")

_HOUR_S = 3600
_CODE_DIGITS = 6

# KEYS[1] = counter; ARGV[1] = window seconds. Returns {count, ttl}; repairs a counter that lost its TTL.
_COUNT = """
local c = redis.call('INCR', KEYS[1])
if c == 1 or redis.call('TTL', KEYS[1]) < 0 then redis.call('EXPIRE', KEYS[1], ARGV[1]) end
return {c, redis.call('TTL', KEYS[1])}
"""

# KEYS[1] = code hash; ARGV[1] = expected hash, ARGV[2] = max attempts.
_VERIFY = """
local h = redis.call('HGET', KEYS[1], 'h')
if not h then return 'expired' end
local attempts = redis.call('HINCRBY', KEYS[1], 'attempts', 1)
if h == ARGV[1] then redis.call('DEL', KEYS[1]) return 'ok' end
if attempts >= tonumber(ARGV[2]) then redis.call('DEL', KEYS[1]) return 'locked' end
return 'invalid'
"""


def _purpose_kind(purpose: str) -> str:
    """`guardian:<user id>` and `login` get separate per-phone quotas."""
    return purpose.split(":", 1)[0]


class OtpService:
    def __init__(self, redis: Redis, settings: Settings, sender: OtpSender) -> None:
        self._redis = redis
        self._settings = settings
        self._sender = sender
        self._count = redis.register_script(_COUNT)
        self._verify = redis.register_script(_VERIFY)

    async def request(self, phone: str, purpose: str, ip: str) -> dict[str, int]:
        cooldown_key = f"otp:cooldown:{purpose}:{phone}"
        if not await self._redis.set(cooldown_key, 1, nx=True, ex=self._settings.otp_resend_after_s):
            ttl = await self._redis.ttl(cooldown_key)
            raise AppError(
                "otp_cooldown", "Wait before asking for another code.", 429, retry_after_s=max(ttl, 1)
            )
        await self.count_or_refuse(
            f"otp:rate:{_purpose_kind(purpose)}:phone:{phone}", self._settings.otp_per_phone_per_hour
        )
        await self.count_or_refuse(f"otp:rate:ip:{ip}", self._settings.otp_per_ip_per_hour)

        code = f"{secrets.randbelow(10**_CODE_DIGITS):0{_CODE_DIGITS}d}"
        key = f"otp:{purpose}:{phone}"
        async with self._redis.pipeline(transaction=True) as pipe:
            pipe.delete(key)
            pipe.hset(key, mapping={"h": self._hash(phone, purpose, code), "attempts": 0})
            pipe.expire(key, self._settings.otp_ttl_s)
            await pipe.execute()
        try:
            await self._sender.send(phone, code, purpose)
        except Exception as exc:
            logger.exception("OTP send failed for purpose %s", _purpose_kind(purpose))
            await self._redis.delete(key, cooldown_key)
            raise AppError(
                "otp_send_failed", "We could not send the code. Try again in a minute.", 503
            ) from exc
        return {"expires_in_s": self._settings.otp_ttl_s, "resend_after_s": self._settings.otp_resend_after_s}

    async def verify(self, phone: str, code: str, purpose: str) -> None:
        outcome = await self._verify(
            keys=[f"otp:{purpose}:{phone}"],
            args=[self._hash(phone, purpose, code), self._settings.otp_max_attempts],
        )
        if outcome == "ok":
            return
        if outcome == "locked":
            raise AppError("otp_locked", "Too many wrong codes. Ask for a new one.", 423)
        if outcome == "invalid":
            raise AppError("otp_invalid", "The code is not right. Try again.", 400)
        raise AppError("otp_expired", "The code has expired. Ask for a new one.", 400)

    async def count_or_refuse(
        self, key: str, limit: int, message: str = "Too many codes requested. Try later."
    ) -> None:
        """Counts one attempt in an hourly window; over `limit` answers `rate_limited` (429)."""
        count, ttl = await self._count(keys=[key], args=[_HOUR_S])
        if int(count) > limit:
            raise AppError("rate_limited", message, 429, retry_after_s=max(int(ttl), 1))

    async def limit_social(self, ip: str) -> None:
        """Apple/Google token checks per client address (sign-in and deletion share the budget)."""
        await self.count_or_refuse(
            f"social:rate:ip:{ip}",
            self._settings.social_per_ip_per_hour,
            "Too many sign-in attempts. Try later.",
        )

    def _hash(self, phone: str, purpose: str, code: str) -> str:
        message = f"{purpose}:{phone}:{code}".encode()
        return hmac.new(self._settings.otp_pepper.encode(), message, hashlib.sha256).hexdigest()
