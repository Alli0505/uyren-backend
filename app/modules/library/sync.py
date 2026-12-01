"""Brings the library copy up to date with tilmate, one source at a time (docs/library-v1.md).

Pages are written as they arrive (only rows whose content changed are rewritten), all in one transaction:
if tilmate answers with nothing, or a sync would retire more than a fifth of a source at once, nothing is
kept unless `force` is set after a human has checked.
"""

import hashlib
import json
import logging
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol, cast

from sqlalchemy import CursorResult, String, and_, any_, bindparam, func, or_, select, update
from sqlalchemy.dialects.postgresql import ARRAY, insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.content.models import ContentVersion
from app.modules.library.models import LibraryItem
from app.modules.library.sources import CONTENT_VERSION, SOURCES, Source

logger = logging.getLogger("uyren.library")
MAX_RETIRE_SHARE = 0.2
LEVELS = ("A1", "A2", "B1", "B2", "C1", "C2")


class LibrarySyncRefused(Exception):
    """The download looks wrong (empty, or would retire too much); nothing was changed."""


class LibrarySource(Protocol):
    async def content_version(self) -> str: ...
    def pages(self, path: str, order: str, page_size: int = 1000) -> Any: ...


@dataclass(frozen=True)
class LibrarySyncResult:
    source: str
    changed: bool
    version: str
    seen: int = 0
    written: int = 0
    retired: int = 0


def _hash(row: dict[str, Any]) -> str:
    return hashlib.md5(
        json.dumps(row, sort_keys=True, ensure_ascii=False).encode(), usedforsecurity=False
    ).hexdigest()


def _values(source: Source, row: dict[str, Any], now: datetime) -> dict[str, Any] | None:
    key = row.get(source.key)
    if not isinstance(key, str) or not key or len(key) > 48:
        return None
    level = row.get("level") if row.get("level") in LEVELS else None
    topic = row.get(source.topic) if source.topic else None
    return {
        "source": source.name,
        "id": key,
        "level": level,
        "topic": topic if isinstance(topic, str) and len(topic) <= 24 else None,
        "payload": row,
        "payload_hash": _hash(row),
        "synced_at": now,
        "retired_at": None,
    }


async def _version(client: LibrarySource, source: Source, now: datetime) -> str:
    if source.versioned_by == CONTENT_VERSION:
        return await client.content_version()
    year, week, _ = now.isocalendar()
    return f"week-{year}-{week:02d}"


async def _write_page(session: AsyncSession, values: list[dict[str, Any]]) -> int:
    statement = insert(LibraryItem).values(values)
    excluded = statement.excluded
    statement = statement.on_conflict_do_update(
        index_elements=[LibraryItem.source, LibraryItem.id],
        set_={
            "level": excluded.level,
            "topic": excluded.topic,
            "payload": excluded.payload,
            "payload_hash": excluded.payload_hash,
            "synced_at": excluded.synced_at,
            "retired_at": None,
        },
        where=or_(LibraryItem.payload_hash != excluded.payload_hash, LibraryItem.retired_at.is_not(None)),
    )
    result = cast(CursorResult[Any], await session.execute(statement))
    return result.rowcount or 0


def _unseen(source: Source, seen: list[str]) -> Any:
    seen_ids = bindparam("seen", value=seen, type_=ARRAY(String))
    return and_(
        LibraryItem.source == source.name,
        LibraryItem.retired_at.is_(None),
        ~(LibraryItem.id == any_(seen_ids)),
    )


async def _retire(session: AsyncSession, source: Source, seen: list[str], now: datetime, force: bool) -> int:
    active = await session.scalar(
        select(func.count()).where(LibraryItem.source == source.name, LibraryItem.retired_at.is_(None))
    )
    to_retire = await session.scalar(select(func.count()).where(_unseen(source, seen))) or 0
    if active and to_retire > MAX_RETIRE_SHARE * active and not force:
        raise LibrarySyncRefused(f"{source.name} would retire {to_retire} of {active} rows; rerun with force")
    if to_retire:
        await session.execute(update(LibraryItem).where(_unseen(source, seen)).values(retired_at=now))
    return to_retire


async def sync_source(
    session: AsyncSession, client: LibrarySource, name: str, now: datetime, force: bool = False
) -> LibrarySyncResult:
    source = SOURCES[name]
    version = await _version(client, source, now)
    state_key = f"library:{name}"
    state = await session.get(ContentVersion, state_key)
    if state is not None and state.version == version and not force:
        return LibrarySyncResult(name, changed=False, version=version)
    seen: list[str] = []
    written = 0
    try:
        async for page in client.pages(source.path, source.order, source.page_size):
            values = [v for v in (_values(source, row, now) for row in page) if v is not None]
            unique = list({v["id"]: v for v in values}.values())  # a repeated id would fail the upsert
            if unique:
                written += await _write_page(session, unique)
                seen.extend(v["id"] for v in unique)
        if not seen:
            raise LibrarySyncRefused(f"tilmate returned no rows for {name}")
        retired = await _retire(session, source, seen, now, force)
        if state is None:
            session.add(ContentVersion(source=state_key, version=version, synced_at=now))
        else:
            state.version, state.synced_at = version, now
        await session.commit()
    except BaseException:
        await session.rollback()
        raise
    logger.info("Library %s %s: %d rows, %d written, %d retired", name, version, len(seen), written, retired)
    return LibrarySyncResult(name, True, version, seen=len(seen), written=written, retired=retired)


async def sync_library(
    session: AsyncSession, client: LibrarySource, now: datetime, force: bool = False
) -> list[LibrarySyncResult]:
    """Every source; one that fails is logged and the others still sync."""
    results = []
    for name in SOURCES:
        try:
            results.append(await sync_source(session, client, name, now, force))
        except Exception:
            logger.exception("Library sync of %s failed; the others go on", name)
    return results
