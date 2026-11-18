"""Brings the local mirror up to date with tilmate when its speaking version changes."""

import logging
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.content.models import ContentVersion, TilmateTask

logger = logging.getLogger("uyren.content")
SOURCE = "speaking"
MAX_RETIRE_SHARE = 0.2


class SyncRefused(Exception):
    """The download looks wrong (empty, or would retire too much); nothing was changed."""


class SpeakingSource(Protocol):
    async def speaking_version(self) -> str: ...
    async def speaking_tasks(self, published_only: bool = False) -> list[dict[str, Any]]: ...


@dataclass(frozen=True)
class SyncResult:
    changed: bool
    version: str
    added: int = 0
    updated: int = 0
    retired: int = 0


def _apply(task: TilmateTask, row: dict[str, Any], version: str, now: datetime) -> None:
    task.level = row["level"]
    task.type = row["type"]
    task.type_ord = int(row["type_ord"])
    task.theme = row["theme"]
    task.title = row["title_en"]
    task.status = row["status"]
    task.payload = row
    task.source_version = version
    task.synced_at = now
    task.retired_at = None


async def sync_speaking(
    session: AsyncSession,
    source: SpeakingSource,
    now: datetime,
    published_only: bool = False,
    force: bool = False,
) -> SyncResult:
    """Refuses (changing nothing) when tilmate answers with nothing, or when more than a fifth of the
    active tasks would be retired at once, unless `force` is set after a human has checked."""
    version = await source.speaking_version()
    state = await session.get(ContentVersion, SOURCE)
    if state is not None and state.version == version:
        return SyncResult(changed=False, version=version)

    rows = {row["id"]: row for row in await source.speaking_tasks(published_only=published_only)}
    existing = {task.id: task for task in (await session.scalars(select(TilmateTask))).all()}
    active = [task_id for task_id, task in existing.items() if task.retired_at is None]
    to_retire = [task_id for task_id in active if task_id not in rows]
    if active and not rows:
        raise SyncRefused(f"tilmate returned an empty task list for version {version}")
    if active and len(to_retire) > MAX_RETIRE_SHARE * len(active) and not force:
        raise SyncRefused(
            f"version {version} would retire {len(to_retire)} of {len(active)} tasks; rerun with force"
        )
    added = updated = retired = 0
    for task_id, row in rows.items():
        task = existing.get(task_id)
        if task is None:
            task = TilmateTask(id=task_id)
            session.add(task)
            added += 1
        elif task.payload != row or task.retired_at is not None:
            updated += 1
        _apply(task, row, version, now)
    for task_id, task in existing.items():
        if task_id not in rows and task.retired_at is None:
            task.retired_at = now
            retired += 1

    if state is None:
        session.add(ContentVersion(source=SOURCE, version=version, synced_at=now))
    else:
        state.version, state.synced_at = version, now
    await session.commit()
    logger.info("Speaking sync %s: +%d ~%d -%d", version, added, updated, retired)
    return SyncResult(changed=True, version=version, added=added, updated=updated, retired=retired)
