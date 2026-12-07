"""`GET /v1/missions/{ref}` (the task to answer) and `PUT /v1/answers/{id}` (one sent answer).
See docs/answers-v1.md."""

import asyncio
import logging
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, status
from pydantic import BaseModel, Field

from app.core.deps import ClockDep, SessionDep
from app.core.errors import AppError, envelope
from app.core.ratelimit import HOUR_S
from app.modules.answers.audio import (
    COMPRESSED_TYPES,
    WAV_TYPES,
    AudioToolMissing,
    NotAnswerAudio,
    max_compressed_bytes,
    media_type,
)
from app.modules.answers.service import Answer, AnswerConflict, QuotaUsed, existing_run, store_answer
from app.modules.answers.wav import (
    ANSWER_MIN_S,
    CHANNELS,
    LENGTH_SLACK_S,
    SAMPLE_BYTES,
    SAMPLE_RATE,
    NotAnswerWav,
    WavInfo,
    inspect_wav,
    max_seconds,
    max_wav_bytes,
)
from app.modules.consent.models import GRANTED
from app.modules.consent.service import consent_status
from app.modules.getready.service import MAX_KEEP_IDS, get_ready_view, keep_words
from app.modules.identity.deps import CurrentUser, user_limit
from app.modules.mission.catalog import load_script
from app.modules.mission.runs import AccountClosed, MissionRun
from app.modules.mission.script import PLACEMENT_REF, MissionScript

router = APIRouter(prefix="/v1", tags=["answers"])
UPLOAD_DEADLINE_S = 120  # a slow phone link still gets the longest answer through; a trickle does not hold on
logger = logging.getLogger("uyren.answers")
_SENDS = [Depends(user_limit("answers", "answers_per_user_per_hour", HOUR_S))]
_PRACTICE_WRITES = [Depends(user_limit("practice", "practice_writes_per_user_per_hour", HOUR_S))]
MAX_REF_LENGTH = 64


async def _script(session: SessionDep, request: Request, ref: str) -> MissionScript:
    allow_drafts = not request.app.state.settings.tilmate_published_only
    script = None if ref == PLACEMENT_REF else await load_script(session, ref, allow_drafts)
    if script is None or not script.points:
        raise AppError("mission_not_found", "Unknown mission", 404)
    return script


def mission_view(script: MissionScript) -> dict:
    card = script.card
    return {
        "id": script.ref,
        "task_id": script.task_id,
        "title": script.title,
        "level": script.level,
        "type_name_kk": script.type_name_kk,
        "type_name_ru": script.type_name_ru,
        "instruction_kk": script.answer_instruction_kk,
        "instruction_ru": script.answer_instruction_ru,
        "type_name_en": script.type_name_en,
        "instruction_en": script.answer_instruction_en,
        "card": {
            "title": card.title,
            "situation": card.situation,
            "lines": list(card.lines),
            "format": card.format,
        },
        "points": [{"id": p.id, "goal": p.goal} for p in script.points],
        "timing": {
            "prep_s": script.prep_s,
            "speak_min_s": script.speak_min_s,
            "speak_max_s": script.speak_max_s,
        },
        "answer": {
            "min_s": ANSWER_MIN_S,
            "warn_below_s": script.speak_min_s // 2,  # tilmate: warn "too short", sending is still allowed
            "max_s": max_seconds(script.speak_max_s),  # the app stops recording here
            "formats": ["audio/mp4", "audio/wav"],
            "sample_rate": SAMPLE_RATE,
            "channels": CHANNELS,
            "bits": SAMPLE_BYTES * 8,
        },
    }


@router.get("/missions/{ref}")
async def get_mission(ref: str, request: Request, user: CurrentUser, session: SessionDep) -> dict:
    script = await _script(session, request, ref[:MAX_REF_LENGTH])
    view = mission_view(script)
    try:
        view["get_ready"] = await get_ready_view(session, script, user.id)
    except Exception:  # noqa: BLE001  Get ready is never a gate: the card still opens without it.
        logger.exception("get_ready failed for %s", script.task_id)
        view["get_ready"] = None
    return envelope(view)


class GetReadyBody(BaseModel):
    word_ids: list[Annotated[str, Field(max_length=48)]] = Field(max_length=MAX_KEEP_IDS)


@router.post("/missions/{ref}/get-ready", dependencies=_PRACTICE_WRITES)
async def get_ready_done(
    ref: str, body: GetReadyBody, request: Request, user: CurrentUser, session: SessionDep, clock: ClockDep
) -> dict:
    """The learner tapped "I'm ready": this task's Get ready words join their list. Never counts a mission."""
    script = await _script(session, request, ref[:MAX_REF_LENGTH])
    added = await keep_words(session, script, user.id, body.word_ids, clock())
    await session.commit()
    return envelope({"added": added})


async def _read_body(request: Request, limit: int) -> bytes:
    try:
        return await asyncio.wait_for(_stream_body(request, limit), UPLOAD_DEADLINE_S)
    except TimeoutError:
        raise AppError("upload_timeout", "The upload took too long. Try again.", 408) from None


async def _stream_body(request: Request, limit: int) -> bytes:
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > limit:
        raise AppError("answer_too_large", "The recording is too long", 413)
    chunks: list[bytes] = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > limit:
            raise AppError("answer_too_large", "The recording is too long", 413)
        chunks.append(chunk)
    return b"".join(chunks)


def _format_error() -> AppError:
    return AppError("answer_format", "Send an .m4a (AAC) or a 16 kHz mono 16-bit WAV recording", 415)


def _upload_limit(kind: str, max_s: int) -> int:
    if kind in WAV_TYPES:
        return max_wav_bytes(max_s)
    if kind in COMPRESSED_TYPES:
        return max_compressed_bytes(max_s)
    raise _format_error()


async def _as_wav(request: Request, body: bytes, kind: str, max_s: int) -> bytes:
    if kind in WAV_TYPES:
        return body
    try:
        return await request.app.state.transcoder.to_wav(body, kind, max_s)
    except NotAnswerAudio:
        raise _format_error() from None
    except AudioToolMissing:
        raise AppError("audio_unavailable", "Recordings cannot be received right now", 503) from None


def _checked(wav: bytes, max_s: int) -> WavInfo:
    try:
        info = inspect_wav(wav)
    except NotAnswerWav:
        raise _format_error() from None
    if info.duration_ms < ANSWER_MIN_S * 1000:
        raise AppError("answer_too_short", "The recording is too short", 422)
    if info.duration_ms > (max_s + LENGTH_SLACK_S) * 1000:
        raise AppError("answer_too_long", "The recording is too long", 422)
    return info


def _accepted(run_id: uuid.UUID) -> dict:
    return envelope({"run_id": str(run_id), "status": "queued"})


async def _store(request: Request, answer: Answer) -> bool:
    state = request.app.state
    try:
        return await store_answer(
            state.sessionmaker, state.audio_store, answer, state.clock(), state.settings.free_missions_per_day
        )
    except QuotaUsed:
        raise AppError("quota_exceeded", "Today's free mission is used", 402) from None
    except AnswerConflict:
        raise AppError("answer_conflict", "This answer id is already used", 409) from None
    except AccountClosed:
        raise AppError("token_invalid", "Sign in again.", 401) from None


async def _after_store(request: Request, answer: Answer) -> None:
    state = request.app.state
    await state.mission_guards.add_audio(answer.user_id, answer.duration_ms / 1000)
    try:
        await state.grading_queue.enqueue(answer.id)
    except Exception:
        logger.warning(
            "Could not enqueue grading for answer %s; the sweeper will retry", answer.id, exc_info=True
        )


@router.put("/answers/{answer_id}", status_code=status.HTTP_202_ACCEPTED, dependencies=_SENDS)
async def send_answer(
    answer_id: uuid.UUID,
    request: Request,
    user: CurrentUser,
    session: SessionDep,
    mission: str = Query(max_length=MAX_REF_LENGTH),
) -> dict:
    if (await consent_status(session, user.id)).status != GRANTED:
        raise AppError("consent_required", "Recording needs granted consent", 403)
    script = await _script(session, request, mission)
    try:
        if existing_run(await session.get(MissionRun, answer_id), user.id, script):
            return _accepted(answer_id)  # a resend: the first send already counted and queued it
    except AnswerConflict:
        raise AppError("answer_conflict", "This answer id is already used", 409) from None
    # The upload can take a while on a phone link: no pooled DB connection is held while it streams in.
    await session.close()
    kind, max_s = media_type(request.headers.get("content-type", "")), max_seconds(script.speak_max_s)
    body = await _read_body(request, _upload_limit(kind, max_s))
    wav = await _as_wav(request, body, kind, max_s)
    info = _checked(wav, max_s)
    if await request.app.state.mission_guards.audio_left_s(user.id) < info.duration_ms / 1000:
        raise AppError("daily_audio_limit", "You have spoken enough for today. Come back tomorrow.", 429)
    answer = Answer(answer_id, user.id, script, wav, info.duration_ms)
    if await _store(request, answer):
        await _after_store(request, answer)
    return _accepted(answer_id)
