"""Brings the writing mirror up to date when tilmate's writing version changes, with the same safety rules as
the speaking sync (docs/curriculum-v1.md). Until api.tilmate.kz is reachable, dev and tests load a committed
fixture instead (`load_fixture`), which production refuses."""

import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Any, Protocol

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.content.models import ContentVersion
from app.modules.content.sync import MAX_RETIRE_SHARE, SyncRefused, SyncResult
from app.modules.content.writing_models import WritingReference, WritingTask

logger = logging.getLogger("uyren.content")
SOURCE = "writing"
REFERENCE_ID = "writing"
FIXTURE = Path(__file__).resolve().parent.parent / "writing" / "fixtures" / "sample.json"


class WritingSource(Protocol):
    async def writing_version(self) -> str: ...
    async def writing_tasks(self, published_only: bool = False) -> list[dict[str, Any]]: ...
    async def writing_models(self) -> list[dict[str, Any]]: ...
    async def writing_reference(self) -> dict[str, Any]: ...


class _FixtureSource:
    def __init__(self, data: dict[str, Any]) -> None:
        self._data = data

    async def writing_version(self) -> str:
        return str(self._data["version"])

    async def writing_tasks(self, published_only: bool = False) -> list[dict[str, Any]]:
        return list(self._data["tasks"])

    async def writing_models(self) -> list[dict[str, Any]]:
        return list(self._data["models"])

    async def writing_reference(self) -> dict[str, Any]:
        return {key: self._data[key] for key in ("criteria", "rubric", "bands")}


def _apply(
    task: WritingTask, row: dict[str, Any], model: dict[str, Any] | None, version: str, now: datetime
) -> None:
    task.level = row["level"]
    task.type = row["type"]
    task.type_ord = int(row.get("type_ord") or 0)
    task.title = row["title_en"]
    task.status = row["status"]
    task.payload = row
    task.model = model
    task.source_version = version
    task.synced_at = now
    task.retired_at = None


async def _store_reference(
    session: AsyncSession, reference: dict[str, Any], version: str, now: datetime
) -> None:
    row = await session.get(WritingReference, REFERENCE_ID)
    if row is None:
        row = WritingReference(id=REFERENCE_ID)
        session.add(row)
    row.version = version
    row.criteria = list(reference["criteria"])
    row.rubric = list(reference["rubric"])
    row.bands = list(reference["bands"])
    row.synced_at = now


async def sync_writing(
    session: AsyncSession,
    source: WritingSource,
    now: datetime,
    published_only: bool = False,
    force: bool = False,
) -> SyncResult:
    """Refuses (changing nothing) when tilmate answers with no tasks, or when more than a fifth of the active
    tasks would be retired at once, unless `force` is set after a human has checked."""
    version = await source.writing_version()
    state = await session.get(ContentVersion, SOURCE)
    if state is not None and state.version == version:
        return SyncResult(changed=False, version=version)

    rows = {row["id"]: row for row in await source.writing_tasks(published_only=published_only)}
    models = {
        row["id"]: row for row in await source.writing_models() if isinstance(row, dict) and "id" in row
    }
    existing = {task.id: task for task in (await session.scalars(select(WritingTask))).all()}
    active = [task_id for task_id, task in existing.items() if task.retired_at is None]
    to_retire = [task_id for task_id in active if task_id not in rows]
    if not rows:
        raise SyncRefused(f"tilmate returned no writing tasks for version {version}")
    if active and len(to_retire) > MAX_RETIRE_SHARE * len(active) and not force:
        raise SyncRefused(
            f"writing version {version} would retire {len(to_retire)} of {len(active)} tasks;"
            " rerun with force"
        )
    added = updated = retired = 0
    for task_id, row in rows.items():
        task = existing.get(task_id)
        if task is None:
            task = WritingTask(id=task_id)
            session.add(task)
            added += 1
        elif task.payload != row or task.model != models.get(task_id) or task.retired_at is not None:
            updated += 1
        _apply(task, row, models.get(task_id), version, now)
    for task_id in to_retire:
        existing[task_id].retired_at = now
        retired += 1
    await _store_reference(session, await source.writing_reference(), version, now)
    if state is None:
        session.add(ContentVersion(source=SOURCE, version=version, synced_at=now))
    else:
        state.version, state.synced_at = version, now
    await session.commit()
    logger.info("Writing sync %s: +%d ~%d -%d", version, added, updated, retired)
    return SyncResult(changed=True, version=version, added=added, updated=updated, retired=retired)


async def load_fixture(session: AsyncSession, now: datetime, published_only: bool) -> SyncResult:
    """The committed sample tasks (dev and tests only): refused where only published tilmate content may be
    shown, so the fixture can never reach learners."""
    if published_only:
        raise SyncRefused("the writing fixture is for development only (UYREN_TILMATE_PUBLISHED_ONLY is set)")
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    return await sync_writing(session, _FixtureSource(data), now, force=True)
