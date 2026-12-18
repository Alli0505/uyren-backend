"""Sign-in limits per client address, kept in Redis: Apple/Google token checks per hour and new accounts
per day. Fail closed: with Redis down, sign-in answers an error instead of going unlimited."""

from redis.asyncio import Redis

from app.core.config import Settings
from app.core.errors import AppError
from app.core.ratelimit import COUNT_SCRIPT, DAY_S, HOUR_S


class SignInLimiter:
    def __init__(self, redis: Redis, settings: Settings) -> None:
        self._redis = redis
        self._settings = settings
        self._count = redis.register_script(COUNT_SCRIPT)

    async def limit_social(self, ip: str) -> None:
        """Counts one Apple/Google token check; over the hourly limit answers `rate_limited` (429)."""
        count, ttl = await self._count(keys=[f"social:rate:ip:{ip}"], args=[HOUR_S])
        if int(count) > self._settings.social_per_ip_per_hour:
            raise AppError(
                "rate_limited", "Too many sign-in attempts. Try later.", 429, retry_after_s=max(int(ttl), 1)
            )

    async def check_new_account(self, ip: str) -> None:
        """Before an account is made: refuses when the address has already made its daily number of
        accounts. Only accounts actually created count (`count_new_account`)."""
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

    @staticmethod
    def _new_account_key(ip: str) -> str:
        return f"rl:new_account:ip:{ip}"
