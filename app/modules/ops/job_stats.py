"""The worker's last reminder run, kept in Redis so the API's `/metrics` can expose it (docs/hardening-v1.md).

The worker writes one hash at the end of every run; the API reads it at scrape time. A run that crashes
writes nothing, so its timestamp goes stale and the "reminders not running" alert fires.
"""

import logging
from dataclasses import dataclass
from datetime import datetime
from typing import Any

logger = logging.getLogger("uyren.ops")

REMINDERS_KEY = "uyren:ops:reminders:last_run"
FINISHED_AT = "finished_at"


@dataclass(frozen=True)
class JobRun:
    finished_at: float
    counts: dict[str, int]


async def publish_reminder_run(redis: Any, finished_at: datetime, stats: dict[str, int]) -> None:
    """Never raises: losing a metric must not fail the job."""
    if redis is None:
        return
    mapping = {FINISHED_AT: repr(finished_at.timestamp()), **{k: str(v) for k, v in stats.items()}}
    try:
        await redis.hset(REMINDERS_KEY, mapping=mapping)
    except Exception:
        logger.warning("Could not publish the reminder run's counts", exc_info=True)


def _text(raw: Any) -> str:
    return raw.decode() if isinstance(raw, bytes) else str(raw)


async def read_reminder_run(redis: Any) -> JobRun | None:
    """The last run, or None if none was recorded or the record is unreadable."""
    raw = await redis.hgetall(REMINDERS_KEY)
    fields = {_text(k): _text(v) for k, v in raw.items()}
    try:
        finished_at = float(fields.pop(FINISHED_AT))
        counts = {key: int(value) for key, value in fields.items()}
    except (KeyError, ValueError):
        return None
    return JobRun(finished_at, counts)
