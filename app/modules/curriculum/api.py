"""`/v1/path`: the learner's units and missions for one level."""

from typing import Annotated, Literal

from fastapi import APIRouter, Header, Query

from app.core.deps import ClockDep, SessionDep
from app.core.errors import envelope
from app.modules.curriculum.access import set_access
from app.modules.curriculum.service import path_for
from app.modules.identity.deps import CurrentUser
from app.modules.placement.levelup import level_up_if_complete
from app.modules.placement.service import learner_level_view
from app.modules.review.detours import open_detour

router = APIRouter(prefix="/v1", tags=["curriculum"])

Level = Literal["A1", "A2", "B1", "B2", "C1"]


def knows_writing(kinds: str | None) -> bool:
    """The app lists the extra mission kinds it can open in `X-Uyren-Kinds` (docs/writing-v1.md)."""
    return "writing" in {k.strip().lower() for k in (kinds or "").split(",")}


@router.get("/path")
async def get_path(
    user: CurrentUser,
    session: SessionDep,
    clock: ClockDep,
    level: Annotated[Level, Query()] = "A1",
    x_uyren_kinds: Annotated[str | None, Header(max_length=200)] = None,
) -> dict:
    writing = knows_writing(x_uyren_kinds)
    access = await set_access(session, user.id, clock())
    path = await path_for(session, user.id, level, writing=writing, access=access)
    # Finishing every mission of the learner's level moves them up; `learner_level` says where they are now,
    # whatever level this path was asked for.
    await level_up_if_complete(session, user.id, clock(), known_path=path if writing else None)
    return envelope(
        {
            **path,
            "detour": await open_detour(session, user.id),
            "learner_level": await learner_level_view(session, user.id),
        }
    )
