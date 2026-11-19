"""Where missions come from (curriculum missions or free practice on any tilmate task) and where runs go."""

import re
import uuid
from collections.abc import Awaitable, Callable
from typing import Protocol

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.clock import Clock
from app.modules.content.models import TilmateTask
from app.modules.curriculum.models import PUBLISHED, CurriculumVersion, Mission, Unit
from app.modules.mission.runs import (
    TurnRecord,
    lock_live_run_owner,
    record_finish,
    record_start,
    record_turn,
)
from app.modules.mission.script import PLACEMENT_REF, MissionScript, script_from_task
from app.modules.speech.audio_store import AudioStore

TASK_ID_PATTERN = r"^S-(A1|A2|B1|B2|C1)-[A-Z]{2}-\d{2,3}$"
_TASK_ID = re.compile(TASK_ID_PATTERN)


def is_task_id(ref: str) -> bool:
    """Whether `ref` is exactly a tilmate speaking task id (what a free run is started with)."""
    return _TASK_ID.fullmatch(ref) is not None


class MissionCatalog(Protocol):
    async def get(self, ref: str) -> MissionScript | None: ...


class RunRecorder(Protocol):
    async def start(self, user_id: uuid.UUID, script: MissionScript) -> uuid.UUID: ...
    async def turn(self, run_id: uuid.UUID, record: TurnRecord, audio: bytes) -> None: ...
    async def finish(self, run_id: uuid.UUID, turns: int, covered: list[str], total: int) -> None: ...


async def load_script(
    session: AsyncSession, ref: str, allow_draft_tasks: bool = False
) -> MissionScript | None:
    """`ref` is a mission of the published curriculum (a path mission) or a tilmate task id (free practice).

    Draft tilmate tasks are startable only when `allow_draft_tasks` (development builds).
    """
    if ref == PLACEMENT_REF:
        from app.modules.placement.script import placement_script  # placement builds on mission scripts

        return placement_script()
    mission_id: uuid.UUID | None = None
    task_id = ref
    if not _TASK_ID.match(ref):
        try:
            mission_id = uuid.UUID(ref)
        except ValueError:
            return None
        task_id = await session.scalar(
            select(Mission.tilmate_task_id)
            .join(Unit, Unit.id == Mission.unit_id)
            .join(CurriculumVersion, CurriculumVersion.id == Unit.version_id)
            .where(Mission.id == mission_id, CurriculumVersion.status == PUBLISHED)
        )
        if task_id is None:
            return None
    task = await session.get(TilmateTask, task_id)
    if task is None or task.retired_at is not None:
        return None
    if task.status != "published" and not allow_draft_tasks:
        return None
    return script_from_task(task.payload, ref=ref, curriculum_mission_id=mission_id)


class DbCatalog:
    def __init__(
        self, sessionmaker: async_sessionmaker[AsyncSession], allow_draft_tasks: bool = True
    ) -> None:
        self._sessionmaker = sessionmaker
        self._allow_draft_tasks = allow_draft_tasks

    async def get(self, ref: str) -> MissionScript | None:
        async with self._sessionmaker() as session:
            return await load_script(session, ref, self._allow_draft_tasks)


class DbRecorder:
    def __init__(
        self,
        sessionmaker: async_sessionmaker[AsyncSession],
        clock: Clock,
        audio: AudioStore,
        after_finish: Callable[[uuid.UUID], Awaitable[None]] | None = None,
    ) -> None:
        self._sessionmaker = sessionmaker
        self._clock = clock
        self._audio = audio
        self._after_finish = after_finish

    async def turn(self, run_id: uuid.UUID, record: TurnRecord, audio: bytes) -> None:
        """Raises AccountClosed, before writing anything, once the learner has deleted their account."""
        async with self._sessionmaker() as session:
            await lock_live_run_owner(session, run_id)
            key = await self._audio.save_turn(run_id, record.index, audio) if audio else None
            await record_turn(session, run_id, record, key, self._clock())

    async def start(self, user_id: uuid.UUID, script: MissionScript) -> uuid.UUID:
        async with self._sessionmaker() as session:
            return await record_start(
                session, user_id, script.curriculum_mission_id, script.task_id, self._clock()
            )

    async def finish(self, run_id: uuid.UUID, turns: int, covered: list[str], total: int) -> None:
        async with self._sessionmaker() as session:
            await record_finish(session, run_id, turns, covered, total, self._clock())
        if self._after_finish is not None:
            await self._after_finish(run_id)
