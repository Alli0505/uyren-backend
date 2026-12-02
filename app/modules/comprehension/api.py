"""Listening and reading missions (docs/listening-reading-v1.md). Always free: never counted against the daily
mission, no Plus needed."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import ClockDep, SessionDep
from app.core.errors import AppError, envelope
from app.core.ratelimit import HOUR_S
from app.modules.comprehension.marking import mark
from app.modules.comprehension.models import ComprehensionRun
from app.modules.comprehension.views import item_view
from app.modules.curriculum.models import Mission
from app.modules.identity.deps import CurrentUser, user_limit
from app.modules.library.models import LibraryItem

router = APIRouter(prefix="/v1/comprehension", tags=["comprehension"])
_writes = [Depends(user_limit("practice", "practice_writes_per_user_per_hour", HOUR_S))]
MAX_ANSWERS = 30


class AnswerIn(BaseModel):
    q_no: int
    answer: Annotated[str, Field(max_length=200)]


class ResultsBody(BaseModel):
    answers: list[AnswerIn] = Field(max_length=MAX_ANSWERS)
    mission_id: uuid.UUID | None = None


async def _item(session: AsyncSession, source: str, item_id: str) -> LibraryItem:
    item = None
    if source in ("listening", "reading"):
        item = await session.get(LibraryItem, (source, item_id[:48]))
    if item is None or item.retired_at is not None:
        raise AppError("item_not_found", "Unknown listening or reading item", 404)
    return item


async def _mission_for(
    session: AsyncSession, mission_id: uuid.UUID | None, item: LibraryItem
) -> uuid.UUID | None:
    """The mission is kept only when it is a path mission pointing at this very item."""
    if mission_id is None:
        return None
    return await session.scalar(
        select(Mission.id).where(
            Mission.id == mission_id, Mission.library_source == item.source, Mission.library_id == item.id
        )
    )


@router.get("/{source}/{item_id}")
async def get_item(source: str, item_id: str, user: CurrentUser, session: SessionDep) -> dict:
    return envelope(item_view(await _item(session, source, item_id)))


@router.post("/{source}/{item_id}/results", dependencies=_writes)
async def post_results(
    source: str, item_id: str, body: ResultsBody, user: CurrentUser, session: SessionDep, clock: ClockDep
) -> dict:
    """Marks every answer again on the server and keeps one finished run. Every question must be answered."""
    item = await _item(session, source, item_id)
    given = {a.q_no: a.answer for a in body.answers}
    questions = [q for q in item.payload.get("questions") or [] if isinstance(q, dict)]
    if any(q.get("q_no") not in given for q in questions):
        raise AppError("answers_incomplete", "Every question needs an answer", 422)
    correct = sum(mark(q, given[q["q_no"]]) for q in questions)
    session.add(
        ComprehensionRun(
            user_id=user.id,
            source=item.source,
            item_id=item.id,
            mission_id=await _mission_for(session, body.mission_id, item),
            answers={str(q["q_no"]): given[q["q_no"]] for q in questions},
            correct=correct,
            total=len(questions),
            item_hash=item.payload_hash,
            finished_at=clock(),
        )
    )
    await session.commit()
    return envelope({"correct": correct, "total": len(questions)})
