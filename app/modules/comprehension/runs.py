"""Which clips and texts a learner has finished."""

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.comprehension.models import ComprehensionRun


async def finished_item_ids(session: AsyncSession, user_id: uuid.UUID) -> set[tuple[str, str]]:
    """(source, item id) of every clip and text the learner answered in full. Keyed by item, like speaking
    progress is keyed by task, so it survives new curriculum versions."""
    rows = await session.execute(
        select(ComprehensionRun.source, ComprehensionRun.item_id)
        .where(ComprehensionRun.user_id == user_id)
        .distinct()
    )
    return {(source, item_id) for source, item_id in rows.all()}
