"""Stores one sent answer as a finished, counted run and queues its grading (docs/answers-v1.md).

Quota check, run, turn and assessment row share one transaction under the learner's row lock, so two sends at
once never both use the free mission. The answer id becomes the run id: a resend is the same run.
"""

import logging
import uuid
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.modules.assessment.models import QUEUED, Assessment
from app.modules.billing.entitlements import active_plus
from app.modules.billing.quota import counted_today, within_quota
from app.modules.mission.runs import MissionRun, MissionTurn, lock_live_learner
from app.modules.mission.script import MissionScript
from app.modules.speech.audio_store import AudioStore

logger = logging.getLogger("uyren.answers")
ANSWER_TURN = 1


class AnswerConflict(Exception):
    """The answer id is already a run of another learner or of another mission."""


class QuotaUsed(Exception):
    """A free learner has already used today's mission."""


@dataclass(frozen=True)
class Answer:
    id: uuid.UUID
    user_id: uuid.UUID
    script: MissionScript
    wav: bytes
    duration_ms: int


def existing_run(run: MissionRun | None, user_id: uuid.UUID, script: MissionScript) -> bool:
    """True if `run` is this learner's earlier send of the same answer; raises if the id belongs elsewhere."""
    if run is None:
        return False
    if run.user_id != user_id or run.tilmate_task_id != script.task_id:
        raise AnswerConflict("answer id already used")
    return True


async def _has_room(session: AsyncSession, answer: Answer, now: datetime, daily_limit: int) -> bool:
    if await active_plus(session, answer.user_id, now) is not None:
        return True
    runs = await counted_today(session, answer.user_id, now)
    return within_quota(runs, answer.script.task_id, daily_limit)


def _rows(answer: Answer, audio_key: str, now: datetime) -> tuple[MissionRun, list[object]]:
    script = answer.script
    run = MissionRun(
        id=answer.id,
        user_id=answer.user_id,
        mission_id=script.curriculum_mission_id,
        tilmate_task_id=script.task_id,
        started_at=now,
        finished_at=now,
        counted_at=now,
        turns=1,
        points_covered=[],
        points_total=len(script.points),
    )
    turn = MissionTurn(
        run_id=answer.id,
        index=ANSWER_TURN,
        point_id=None,
        text="",
        languages={},
        rescue=False,
        covered=False,
        audio_key=audio_key,
        needs_transcript=True,
        duration_ms=answer.duration_ms,
        created_at=now,
    )
    assessment = Assessment(
        id=uuid.uuid4(), run_id=answer.id, status=QUEUED, attempts=0, queued_at=now, updated_at=now
    )
    return run, [turn, assessment]


async def _record(
    session: AsyncSession, audio: AudioStore, answer: Answer, now: datetime, limit: int
) -> bool:
    """Writes the run; False if it already existed (a concurrent resend won).

    Raises QuotaUsed, or AccountClosed for a deleted learner."""
    await lock_live_learner(session, answer.user_id, exclusive=True)
    if existing_run(await session.get(MissionRun, answer.id), answer.user_id, answer.script):
        return False
    if not await _has_room(session, answer, now, limit):
        raise QuotaUsed("today's free mission is used")
    # Written only now, under the learner's lock and after the checks: a resend or a refused send never
    # touches the file of a run that exists.
    audio_key = await audio.save_turn(answer.id, ANSWER_TURN, answer.wav)
    try:
        run, children = _rows(answer, audio_key, now)
        session.add(run)
        await session.flush()  # the run before its turn and assessment (foreign keys)
        session.add_all(children)
        await session.commit()
    except Exception:
        await session.rollback()
        await _drop_orphan_audio(audio, answer.id)
        raise
    return True


async def store_answer(
    sessionmaker: async_sessionmaker[AsyncSession],
    audio: AudioStore,
    answer: Answer,
    now: datetime,
    daily_limit: int,
) -> bool:
    """True if a new run was created, False if this answer had already been stored."""
    async with sessionmaker() as session:
        return await _record(session, audio, answer, now, daily_limit)


async def _drop_orphan_audio(audio: AudioStore, run_id: uuid.UUID) -> None:
    """The run was not written, so nothing points at its file (its learner's lock was held throughout)."""
    try:
        await audio.delete_run(run_id)
    except Exception:
        logger.warning("Could not clean up the audio of unsaved answer %s", run_id, exc_info=True)
