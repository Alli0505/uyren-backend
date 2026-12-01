"""Reads from the library copy."""

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.library.models import LibraryItem

LEVEL_ORDER = ("A1", "A2", "B1", "B2", "C1", "C2")


@dataclass(frozen=True)
class GrammarTopic:
    id: str
    level: str
    name_en: str
    name_ru: str
    name_kk: str


def _topic(item: LibraryItem) -> GrammarTopic:
    p = item.payload
    return GrammarTopic(
        id=item.id,
        level=item.level or "",
        name_en=str(p.get("topic_name_en") or ""),
        name_ru=str(p.get("topic_name_ru") or ""),
        name_kk=str(p.get("topic_name_kk") or ""),
    )


async def grammar_topics_upto(session: AsyncSession, level: str) -> list[GrammarTopic]:
    """Grammar topics at or below `level`, in tilmate's order (what a learner of that level may be told to
    practise)."""
    allowed = LEVEL_ORDER[: LEVEL_ORDER.index(level) + 1] if level in LEVEL_ORDER else LEVEL_ORDER
    rows = await session.scalars(
        select(LibraryItem)
        .where(
            LibraryItem.source == "grammar_topics",
            LibraryItem.retired_at.is_(None),
            LibraryItem.level.in_(allowed),
        )
        .order_by(
            LibraryItem.payload["level_ord"].as_integer(), LibraryItem.payload["topic_ord"].as_integer()
        )
    )
    return [_topic(item) for item in rows.all()]
