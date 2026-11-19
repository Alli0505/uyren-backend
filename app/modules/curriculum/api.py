"""`/v1/path`: the learner's units and missions for one level."""

from typing import Annotated, Literal

from fastapi import APIRouter, Query

from app.core.deps import SessionDep
from app.core.errors import envelope
from app.modules.curriculum.service import path_for
from app.modules.identity.deps import CurrentUser
from app.modules.review.detours import open_detour

router = APIRouter(prefix="/v1", tags=["curriculum"])

Level = Literal["A1", "A2", "B1", "B2", "C1"]


@router.get("/path")
async def get_path(user: CurrentUser, session: SessionDep, level: Annotated[Level, Query()] = "A1") -> dict:
    path = await path_for(session, user.id, level)
    return envelope({**path, "detour": await open_detour(session, user.id)})
