"""Hands finished runs and sent texts to the grading worker (arq on Redis)."""

import uuid
from typing import Protocol

from arq import create_pool
from arq.connections import ArqRedis, RedisSettings


class GradingQueue(Protocol):
    async def enqueue(self, run_id: uuid.UUID, retry_tag: str | None = None) -> None: ...
    async def enqueue_writing(self, attempt_id: uuid.UUID, retry_tag: str | None = None) -> None: ...


class PurgeQueue(Protocol):
    async def enqueue_purge(self, user_id: uuid.UUID, retry_tag: str | None = None) -> None: ...


class ArqGradingQueue:
    def __init__(self, redis_url: str) -> None:
        self._settings = RedisSettings.from_dsn(redis_url)
        self._pool: ArqRedis | None = None

    async def enqueue(self, run_id: uuid.UUID, retry_tag: str | None = None) -> None:
        if self._pool is None:
            self._pool = await create_pool(self._settings)
        # Same job id = no-op on a second enqueue; a sweeper re-queue adds a tag so it is a new job.
        job_id = f"grade:{run_id}" if retry_tag is None else f"grade:{run_id}:{retry_tag}"
        await self._pool.enqueue_job("grade_run", str(run_id), _job_id=job_id)

    async def enqueue_writing(self, attempt_id: uuid.UUID, retry_tag: str | None = None) -> None:
        if self._pool is None:
            self._pool = await create_pool(self._settings)
        job_id = f"write:{attempt_id}" if retry_tag is None else f"write:{attempt_id}:{retry_tag}"
        await self._pool.enqueue_job("grade_writing", str(attempt_id), _job_id=job_id)

    async def enqueue_purge(self, user_id: uuid.UUID, retry_tag: str | None = None) -> None:
        if self._pool is None:
            self._pool = await create_pool(self._settings)
        job_id = f"purge:{user_id}" if retry_tag is None else f"purge:{user_id}:{retry_tag}"
        await self._pool.enqueue_job("purge_user_job", str(user_id), _job_id=job_id)

    async def aclose(self) -> None:
        if self._pool is not None:
            await self._pool.aclose()
