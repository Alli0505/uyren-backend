"""Grades one finished run on the six skills (owner's speaking tool, 11 Dec 2026; docs/assessment-v1.md):
collect and transcribe turns, find swear-word candidates, score pronunciation / intonation / fluency (Azure,
Kazakh and Russian stretches left out), grade cover / grammar / vocabulary and write the texts (Claude), then
average, take points off for swear words, sort the skills into «Nicely done» and «Things to improve», and
store the report and mistakes. Swearing no longer stops grading: the attempt is always graded.
"""

import logging
import re
import uuid
from collections import defaultdict
from datetime import datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.assessment.models import (
    DONE,
    PARTIAL,
    QUEUED,
    RUNNING,
    TERMINAL,
    Assessment,
    Mistake,
)
from app.modules.assessment.ports import (
    Clip,
    GradeInput,
    GradeOutput,
    Grader,
    PronunciationResult,
    PronunciationScorer,
    TurnInput,
)
from app.modules.assessment.profanity import AUTO, check, mask
from app.modules.assessment.report import (
    AREA_MAX,
    SIX_SKILLS,
    Area,
    Correction,
    PointResult,
    Report,
    TurnSummary,
    band_for,
    stored_report,
    total_for,
)
from app.modules.assessment.six_skills import (
    SKILLS,
    Candidate,
    Heard,
    counted_swears,
    deduction,
    facts,
    fix_labels,
    heard_for_report,
    heard_words,
    masked_text,
    non_english_spans,
    split_boxes,
    swear_candidates,
    swear_lines,
)
from app.modules.assessment.stub import fallback_texts
from app.modules.content.models import TilmateTask
from app.modules.library.repository import grammar_topics_upto
from app.modules.mission.runs import MissionRun, MissionTurn, lock_live_run_owner
from app.modules.mission.script import PLACEMENT_TASK_ID, MissionScript, script_from_task
from app.modules.practice.mastery import knock_back
from app.modules.practice.words import collect_from_report, mark_used
from app.modules.review.detours import after_report
from app.modules.speech.audio_store import AudioStore
from app.modules.speech.ports import Transcriber, TranscriptionFailed

logger = logging.getLogger("uyren.assessment")
_WORD = re.compile(r"[^\W\d_]+(?:['’][^\W\d_]+)*")
FIRST_REVIEW_AFTER = timedelta(days=1)
RESCUE_BELOW_ENGLISH_SHARE = 0.5
MAX_PRONUNCIATION_WORDS = 10
MAX_HARD_WORDS = 10


def task_context(script: MissionScript) -> str:
    """The task's own wording, so the transcriber spells its names and words as the card does."""
    parts = [script.title, script.card.situation, *script.card.lines, *(p.goal for p in script.points)]
    return "\n".join(part for part in parts if part)


async def _transcribe_pending(
    session: AsyncSession,
    run_id: uuid.UUID,
    turns: list[MissionTurn],
    script: MissionScript,
    transcriber: Transcriber | None,
    audio: AudioStore,
) -> None:
    """Sent answers are stored untranscribed (docs/answers-v1.md); a failure raises and the job is retried."""
    pending = [t for t in turns if t.needs_transcript]
    if not pending:
        return
    if transcriber is None:
        raise TranscriptionFailed("no transcriber configured")
    for turn in pending:
        if not turn.audio_key:
            raise TranscriptionFailed(f"turn {turn.index} of run {run_id} has no recording")
        heard = await transcriber.transcribe(await audio.read(turn.audio_key), task_context(script))
        await lock_live_run_owner(session, run_id)  # a deleted learner gets nothing written
        turn.text = heard.text
        turn.languages = heard.languages
        turn.rescue = bool(heard.text) and heard.english_share < RESCUE_BELOW_ENGLISH_SHARE
        turn.words = [w.as_json() for w in heard.words] or None
        turn.needs_transcript = False
        await session.commit()


async def _is_placement(session: AsyncSession, run_id: uuid.UUID) -> bool:
    task_id = await session.scalar(select(MissionRun.tilmate_task_id).where(MissionRun.id == run_id))
    return task_id == PLACEMENT_TASK_ID


async def _drop_assessment(session: AsyncSession, run_id: uuid.UUID) -> None:
    await session.execute(delete(Assessment).where(Assessment.run_id == run_id))
    await session.commit()


async def close_placement_assessments(session: AsyncSession) -> int:
    """Level checks are never graded; deletes any assessment row one got anyway (older code did). Returns how
    many, so the grading backlog never waits on them."""
    placement_runs = select(MissionRun.id).where(MissionRun.tilmate_task_id == PLACEMENT_TASK_ID)
    result = await session.execute(delete(Assessment).where(Assessment.run_id.in_(placement_runs)))
    await session.commit()
    return result.rowcount or 0


async def queue_assessment(session: AsyncSession, run_id: uuid.UUID, now: datetime) -> None:
    if await _is_placement(session, run_id):  # a level check sets the level; it is never graded
        return
    await session.execute(
        insert(Assessment)
        .values(id=uuid.uuid4(), run_id=run_id, status=QUEUED, attempts=0, queued_at=now, updated_at=now)
        .on_conflict_do_nothing(index_elements=[Assessment.run_id])
    )
    await session.commit()


async def _load(
    session: AsyncSession, run_id: uuid.UUID
) -> tuple[MissionRun, list[MissionTurn], MissionScript]:
    run = await session.get(MissionRun, run_id)
    if run is None:
        raise LookupError(f"run {run_id} not found")
    turns = list(
        (
            await session.scalars(
                select(MissionTurn).where(MissionTurn.run_id == run_id).order_by(MissionTurn.index)
            )
        ).all()
    )
    task = await session.get(TilmateTask, run.tilmate_task_id)
    if task is None:
        raise LookupError(f"task {run.tilmate_task_id} not found")
    return run, turns, script_from_task(task.payload)


def _language_share(turns: list[MissionTurn]) -> dict[str, float]:
    weights: dict[str, float] = defaultdict(float)
    for turn in turns:
        for language, share in (turn.languages or {}).items():
            weights[language] += share * max(turn.duration_ms, 1)
    total = sum(weights.values())
    return (
        {lang: round(w / total, 2) for lang, w in sorted(weights.items(), key=lambda kv: -kv[1])}
        if total
        else {}
    )


def _without_swearing(text: str) -> str:
    """Words the list is sure of, masked in place (same length): a report never shows one."""
    for hit in check(text):
        if hit.decide == AUTO:
            text = text[: hit.start] + mask(text[hit.start : hit.end]) + text[hit.end :]
    return text


def _base_report(status: str, grader: str, script: MissionScript, turns: list[MissionTurn]) -> Report:
    covered = {t.point_id for t in turns if t.covered}
    return Report(
        status=status,
        grader=grader,
        level=script.level,
        languages=_language_share(turns),
        points=[PointResult(id=p.id, goal=p.goal, covered=p.id in covered) for p in script.points],
        turns=[
            TurnSummary(index=t.index, point_id=t.point_id, text=_without_swearing(t.text), rescue=t.rescue)
            for t in turns
        ],
    )


def _with_points(report: Report, script: MissionScript, covered: tuple[str, ...]) -> Report:
    points = [PointResult(id=p.id, goal=p.goal, covered=p.id in covered) for p in script.points]
    return report.model_copy(update={"points": points})


async def _store(session: AsyncSession, run_id: uuid.UUID, report: Report, now: datetime) -> None:
    """Every result is written here, under the learner's row lock: a deleted learner's run gets nothing."""
    await lock_live_run_owner(session, run_id)
    assessment = await session.scalar(select(Assessment).where(Assessment.run_id == run_id))
    if assessment is None:
        assessment = Assessment(run_id=run_id, queued_at=now, updated_at=now, attempts=0)
        session.add(assessment)
    assessment.status = report.status
    assessment.updated_at = now
    assessment.grader = report.grader
    assessment.report = report.model_dump(mode="json")
    assessment.finished_at = now
    await session.commit()


async def _finished_report(session: AsyncSession, run_id: uuid.UUID) -> Report | None:
    """A run that already has a final report keeps it: jobs may run twice, results must not change."""
    assessment = await session.scalar(select(Assessment).where(Assessment.run_id == run_id))
    if assessment is not None and assessment.status in TERMINAL and assessment.report is not None:
        return stored_report(assessment.report)
    return None


async def _refuse_closed_account(session: AsyncSession, run_id: uuid.UUID) -> None:
    """Raises AccountClosed for a deleted learner's run; an unknown run is left to `_load` (LookupError)."""
    if await session.get(MissionRun, run_id) is not None:
        await lock_live_run_owner(session, run_id)


async def _begin(session: AsyncSession, run_id: uuid.UUID, now: datetime) -> None:
    assessment = await session.scalar(select(Assessment).where(Assessment.run_id == run_id))
    if assessment is not None:
        assessment.status = RUNNING
        assessment.attempts += 1
        assessment.updated_at = now
        await session.commit()


async def assess_run(
    session: AsyncSession,
    run_id: uuid.UUID,
    grader: Grader,
    scorer: PronunciationScorer | None,
    audio: AudioStore,
    now: datetime,
    transcriber: Transcriber | None = None,
) -> Report | None:
    """Grades the run once, then updates the learner's detours (also when the report already existed,
    in case the worker stopped between the two). A level check is never graded: None."""
    if await _is_placement(session, run_id):
        await _drop_assessment(session, run_id)
        return None
    report = await _assess(session, run_id, grader, scorer, audio, now, transcriber)
    await after_report(session, run_id, report, now)
    return report


async def _assess(
    session: AsyncSession,
    run_id: uuid.UUID,
    grader: Grader,
    scorer: PronunciationScorer | None,
    audio: AudioStore,
    now: datetime,
    transcriber: Transcriber | None = None,
) -> Report:
    finished = await _finished_report(session, run_id)
    if finished is not None:
        return finished
    await _refuse_closed_account(session, run_id)
    await _begin(session, run_id, now)
    run, turns, script = await _load(session, run_id)
    await _transcribe_pending(session, run_id, turns, script, transcriber, audio)
    if not turns:  # every turn write failed: never score a learner on nothing
        logger.warning("Run %s has no stored turns; giving a partial report", run_id)
        report = _base_report(PARTIAL, "none", script, turns)
        await _store(session, run_id, report, now)
        return report
    topics = await grammar_topics_upto(session, script.level)
    texts = {t.index: t.text for t in turns}
    words = [w for t in turns for w in heard_words(t.index, t.text, t.words, _main_language(t))]
    candidates = swear_candidates(words, texts)
    words = fix_labels(words, candidates, {})
    inputs = [
        TurnInput(t.index, t.point_id, t.text, t.languages or {}, t.rescue, t.covered, t.duration_ms)
        for t in turns
    ]
    durations = {t.index: t.duration_ms for t in turns}
    scores = await _score_speech(turns, inputs, words, scorer, audio, script.level)
    graded = await grader.grade(
        GradeInput(
            script=script,
            turns=inputs,
            pronunciation=scores,
            grammar_topics=topics,
            words=words,
            facts=facts(words, durations),
            swear_candidates=candidates,
        )
    )
    words = fix_labels(words, candidates, graded.language_labels)
    report = _six_skill_report(script, turns, words, candidates, durations, scores, graded)
    if graded.points_covered is not None:
        run.points_covered = [p.id for p in script.points if p.id in graded.points_covered]
    await session.execute(
        delete(Mistake).where(Mistake.run_id == run_id)
    )  # a retry replaces, never duplicates
    session.add_all(
        Mistake(
            user_id=run.user_id,
            run_id=run_id,
            turn_index=c.turn,
            original=c.original,
            better=c.better,
            why_kk=c.why_kk,
            why_ru=c.why_ru,
            why_en=c.why_en,
            topic_id=c.topic_id,
            created_at=now,
            next_review_at=now + FIRST_REVIEW_AFTER,
        )
        for c in report.corrections
    )
    await _update_practice(session, run, report, graded, " ".join(t.text for t in turns), now)
    await _store(session, run_id, report, now)
    return report


def _main_language(turn: MissionTurn) -> str:
    languages = turn.languages or {}
    return max(languages, key=languages.get) if languages else "en"


async def _score_speech(
    turns: list[MissionTurn],
    inputs: list[TurnInput],
    words: list[Heard],
    scorer: PronunciationScorer | None,
    audio: AudioStore,
    level: str,
) -> PronunciationResult | None:
    """Azure hears the English turns; inside them, stretches heard as Kazakh or Russian are left out."""
    if scorer is None:
        return None
    clips = [
        Clip(await audio.read(t.audio_key), non_english_spans(words, t.index))
        for t, i in zip(turns, inputs, strict=True)
        if i.english and t.audio_key
    ]
    return await scorer.score(clips, level) if clips else None


def _measured_score(value: int | None) -> float | None:
    return None if value is None else round(min(max(value, 0), 100) / 100 * AREA_MAX, 1)


def _skills(scores: PronunciationResult | None, graded: GradeOutput) -> list[Area]:
    """All six skills in chart order: the scorer's three (fluency falls back to the grader's estimate when
    there is no scorer), the grader's three; a skill nobody measured is `not_scored`."""
    judged = {a.id: a for a in graded.areas}
    measured = {
        "pronunciation": _measured_score(scores.accuracy) if scores else None,
        "intonation": _measured_score(scores.prosody) if scores else None,
        "fluency": _measured_score(scores.fluency) if scores else None,
    }
    areas = []
    for skill in SKILLS:
        score = measured.get(skill)
        if score is None and skill in judged and not judged[skill].not_scored:
            score = judged[skill].score
        texts = graded.texts.get(skill) or fallback_texts(skill, score)
        areas.append(Area(id=skill, score=score, not_scored=score is None, texts=texts))
    return areas


def _with_box_notes(areas: list[Area], done: list[str]) -> list[Area]:
    """Each skill's short note is the text of the box it sits in (older apps show only the note)."""
    noted = []
    for area in areas:
        if area.not_scored:
            noted.append(area)
            continue
        praise = area.id in done
        notes = {lang: (text.praise if praise else text.improve) for lang, text in area.texts.items()}
        noted.append(
            area.model_copy(
                update={
                    "note_kk": notes.get("kk", ""),
                    "note_ru": notes.get("ru", ""),
                    "note_en": notes.get("en", ""),
                }
            )
        )
    return noted


def _masked_corrections(corrections: list[Correction]) -> list[Correction]:
    return [c.model_copy(update={"original": _without_swearing(c.original)}) for c in corrections]


def _six_skill_report(
    script: MissionScript,
    turns: list[MissionTurn],
    words: list[Heard],
    candidates: list[Candidate],
    durations: dict[int, int],
    scores: PronunciationResult | None,
    graded: GradeOutput,
) -> Report:
    texts = {t.index: t.text for t in turns}
    counted = counted_swears(words, candidates, graded.swear_verdicts)
    last = {c.index: c.last for c in candidates}
    hidden = {j for i, _ in counted for j in range(i, max(last.get(i, i), i) + 1)}
    hidden |= {j for c in candidates if c.decide == AUTO for j in c.indexes}
    areas = _skills(scores, graded)
    average = total_for(areas)
    minus = deduction(counted)
    total = None if average is None else max(0.0, round(average - minus, 1))
    done, improve = split_boxes(areas)
    base = _base_report(DONE, graded.grader, script, turns)
    if graded.points_covered is not None:
        base = _with_points(base, script, graded.points_covered)
    summaries = [
        TurnSummary(
            index=t.index,
            point_id=t.point_id,
            text=_without_swearing(
                masked_text(t.text, words, sorted(i for i in hidden if words[i].turn == t.index))
            ),
            rescue=t.rescue,
            words=heard_for_report(words, t.index, hidden),
        )
        for t in turns
    ]
    return base.model_copy(
        update={
            "version": SIX_SKILLS,
            "provisional": graded.provisional,
            "areas": _with_box_notes(areas, done),
            "average": average,
            "deduction": minus,
            "total": total,
            "band": band_for(total),
            "swears": swear_lines(words, counted, texts, candidates),
            "nicely_done": done,
            "to_improve": improve,
            "facts": facts(words, durations),
            "turns": summaries,
            "corrections": _masked_corrections(graded.corrections),
            "praise_kk": graded.praise_kk,
            "praise_ru": graded.praise_ru,
            "praise_en": graded.praise_en,
            "practise_words": graded.practise_words,
            "praise": graded.praise,
            "priorities": graded.priorities,
            "word_count": sum(len(_WORD.findall(t.text)) for t in turns),
            "pronunciation_words": scores.words[:MAX_PRONUNCIATION_WORDS] if scores else [],
            "hard_words": scores.mispronounced[:MAX_HARD_WORDS] if scores else [],
        }
    )


async def _update_practice(
    session: AsyncSession,
    run: MissionRun,
    report: Report,
    graded: GradeOutput,
    transcript: str,
    now: datetime,
) -> None:
    """Practice follows the report (docs/practice-v1.md); trouble here never costs the learner a report."""
    try:
        async with session.begin_nested():
            # A topic said wrong again is not mastered any more.
            await knock_back(
                session, run.user_id, {c.topic_id for c in graded.corrections if c.topic_id}, now
            )
            # Words already in the list and heard now count as used; then this report's words join the list
            # (so a word is never «used» by the very answer that added it).
            await mark_used(session, run.user_id, transcript, now)
            await collect_from_report(session, run, report, now)
    except Exception:
        logger.exception("Practice update failed for run %s; the report is kept", run.id)


async def mark_partial(session: AsyncSession, run_id: uuid.UUID, now: datetime) -> Report | None:
    """After the last retry: transcript and language share, no scores. Never overwrites a final report.
    A level check is never graded: its row (if any) is removed and None returned."""
    if await _is_placement(session, run_id):
        await _drop_assessment(session, run_id)
        return None
    finished = await _finished_report(session, run_id)
    if finished is None:
        _, turns, script = await _load(session, run_id)
        finished = _base_report(PARTIAL, "none", script, turns)
        await _store(session, run_id, finished, now)
    await after_report(session, run_id, finished, now)  # a partial run still completes a detour
    return finished
