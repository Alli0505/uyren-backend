"""One-time codes in Redis: hashed, single use, with cooldown, attempt and hourly limits.

Every read-modify-write runs as one Lua script, so parallel requests cannot get extra guesses,
redeem a code twice, or leave a counter without an expiry.
"""

import hashlib
import hmac
import logging
import secrets
from typing import Any

from redis.asyncio import Redis

from app.core.config import Settings
from app.core.errors import AppError
from app.core.ratelimit import COUNT_SCRIPT, DAY_S, network_bucket
from app.modules.identity.sender import OtpSender

logger = logging.getLogger("uyren.otp")

_HOUR_S = 3600
_CODE_DIGITS = 6

SMS_GLOBAL_KEY = "otp:sms:global"


def _sms_unavailable(ttl: int) -> AppError:
    return AppError(
        "sms_unavailable", "Codes cannot be sent right now. Try later.", 503, retry_after_s=max(ttl, 1)
    )


# KEYS[1] = code hash; ARGV[1] = expected hash, ARGV[2] = max attempts.
_VERIFY = """
local h = redis.call('HGET', KEYS[1], 'h')
if not h then return 'expired' end
local attempts = redis.call('HINCRBY', KEYS[1], 'attempts', 1)
if h == ARGV[1] then redis.call('DEL', KEYS[1]) return 'ok' end
if attempts >= tonumber(ARGV[2]) then redis.call('DEL', KEYS[1]) return 'locked' end
return 'invalid'
"""

# Like _VERIFY, but a right code is left in place (not used up); a wrong one costs an attempt as usual.
_CHECK = """
local h = redis.call('HGET', KEYS[1], 'h')
if not h then return 'expired' end
if h == ARGV[1] then return 'ok' end
local attempts = redis.call('HINCRBY', KEYS[1], 'attempts', 1)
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
        self._count = redis.register_script(COUNT_SCRIPT)
        self._verify = redis.register_script(_VERIFY)
        self._check = redis.register_script(_CHECK)

    async def request(self, phone: str, purpose: str, ip: str, known_phone: bool = False) -> dict[str, int]:
        """Sends a code. `known_phone`: the number belongs to an account (it may use the SMS budget reserved
        for returning learners). Order: global breaker (read only), cooldown, then address, /24 and phone
        counters; a refusal gives back what it counted, so only sent codes use up budget."""
        await self._sms_breaker(known_phone)
        cooldown_key = f"otp:cooldown:{purpose}:{phone}"
        if not await self._redis.set(cooldown_key, 1, nx=True, ex=self._settings.otp_resend_after_s):
            ttl = await self._redis.ttl(cooldown_key)
            raise AppError(
                "otp_cooldown", "Wait before asking for another code.", 429, retry_after_s=max(ttl, 1)
            )
        counters = [
            (f"otp:rate:ip:{ip}", self._settings.otp_per_ip_per_hour),
            (f"otp:rate:net:{network_bucket(ip)}", self._settings.otp_per_net_per_hour),
            (f"otp:rate:{_purpose_kind(purpose)}:phone:{phone}", self._settings.otp_per_phone_per_hour),
            (SMS_GLOBAL_KEY, self._settings.sms_per_hour_global),
        ]
        counted: list[str] = []
        try:
            for key, limit in counters:
                counted.append(key)
                hits, ttl = await self._count(keys=[key], args=[_HOUR_S])
                if int(hits) > limit:
                    raise self._over(key, int(ttl))
            await self._send(phone, purpose)
        except AppError:
            await self._give_back(counted, cooldown_key)
            raise
        return {"expires_in_s": self._settings.otp_ttl_s, "resend_after_s": self._settings.otp_resend_after_s}

    @staticmethod
    def _over(key: str, ttl: int) -> AppError:
        if key == SMS_GLOBAL_KEY:
            return _sms_unavailable(ttl)
        return AppError(
            "rate_limited", "Too many codes requested. Try later.", 429, retry_after_s=max(ttl, 1)
        )

    async def _give_back(self, counted: list[str], cooldown_key: str) -> None:
        async with self._redis.pipeline(transaction=False) as pipe:
            for key in counted:
                pipe.decr(key)
            pipe.delete(cooldown_key)
            await pipe.execute()

    async def _send(self, phone: str, purpose: str) -> None:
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
            await self._redis.delete(key)
            raise AppError(
                "otp_send_failed", "We could not send the code. Try again in a minute.", 503
            ) from exc

    async def _sms_breaker(self, known_phone: bool) -> None:
        """A cap on SMS for the whole service per hour, so a pumping attack costs at most this much. Part of
        it is kept for numbers that already have an account, so an attacker cannot lock returning learners
        out. Checked before anything is counted."""
        cap = self._settings.sms_per_hour_global
        if not known_phone:
            cap = int(cap * (1 - self._settings.sms_reserved_for_known_share))
        sent = int(await self._redis.get(SMS_GLOBAL_KEY) or 0)
        if sent >= cap:
            logger.error(
                "SMS budget reached (%s of %s/h); codes paused", sent, self._settings.sms_per_hour_global
            )
            raise _sms_unavailable(await self._redis.ttl(SMS_GLOBAL_KEY))

    async def verify(self, phone: str, code: str, purpose: str, ip: str = "unknown") -> None:
        """Checks a code and uses it up. Wrong codes are also counted per phone *and network*: too many lock
        sign-in for that phone from that network only, so nobody can lock a learner out from elsewhere."""
        await self._run(self._verify, phone, code, purpose, ip)

    async def check(self, phone: str, code: str, purpose: str, ip: str = "unknown") -> None:
        """Like `verify`, but a right code stays valid (for a later `verify`). Wrong codes count as usual."""
        await self._run(self._check, phone, code, purpose, ip)

    async def _run(self, script: Any, phone: str, code: str, purpose: str, ip: str) -> None:
        scope = f"{_purpose_kind(purpose)}:{phone}:{network_bucket(ip)}"
        lock_key = f"otp:lock:{scope}"
        locked_for = await self._redis.ttl(lock_key)
        if locked_for > 0:
            raise AppError("otp_locked", "Too many wrong codes. Try later.", 423, retry_after_s=locked_for)
        outcome = await script(
            keys=[f"otp:{purpose}:{phone}"],
            args=[self._hash(phone, purpose, code), self._settings.otp_max_attempts],
        )
        if outcome == "ok":
            return
        if outcome in ("invalid", "locked"):
            await self._count_failure(scope, lock_key)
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

    async def _count_failure(self, scope: str, lock_key: str) -> None:
        failures, _ = await self._count(keys=[f"otp:fail:{scope}"], args=[_HOUR_S])
        if int(failures) >= self._settings.otp_failures_per_phone:
            await self._redis.set(lock_key, 1, ex=self._settings.otp_failure_lock_s)

    def _new_account_key(self, ip: str) -> str:
        return f"rl:new_account:ip:{ip}"

    async def check_new_account(self, ip: str) -> None:
        """Before an account is made (and before a sign-in code is used up): refuses when the address has
        already made its daily number of accounts. Only accounts actually created count."""
        key = self._new_account_key(ip)
        if int(await self._redis.get(key) or 0) >= self._settings.new_accounts_per_ip_per_day:
            ttl = await self._redis.ttl(key)
            raise AppError(
                "rate_limited",
                "Too many new accounts from here. Try tomorrow.",
                429,
                retry_after_s=max(ttl, 1),
            )

    async def count_new_account(self, ip: str) -> None:
        await self._count(keys=[self._new_account_key(ip)], args=[DAY_S])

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
