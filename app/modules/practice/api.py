"""Practice endpoints (docs/practice-v1.md). Never counted against the daily mission; no Plus needed."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from app.core.deps import ClockDep, SessionDep
from app.core.errors import envelope
from app.core.ratelimit import HOUR_S
from app.modules.identity.deps import CurrentUser, user_limit
from app.modules.practice import sets, skills, vocabulary, words
from app.modules.practice.results import Answer, post_results
from app.modules.review.spacing import Result

router = APIRouter(prefix="/v1", tags=["practice"])
_writes = [Depends(user_limit("practice", "practice_writes_per_user_per_hour", HOUR_S))]
MAX_ANSWERS = 20


class WordReviewBody(BaseModel):
    result: Result


class VocabularyResultsBody(BaseModel):
    answers: list[vocabulary.VocabularyAnswer] = Field(max_length=vocabulary.MAX_SIZE)


class ResultsBody(BaseModel):
    answers: list[Answer] = Field(max_length=MAX_ANSWERS)


@router.get("/practice/grammar/topics")  # before the {topic_id} route, which would take "topics"
async def grammar_topics(user: CurrentUser, session: SessionDep) -> dict:
    level = await sets.learner_level(session, user.id)
    return envelope(await skills.topic_list(session, user.id, level))


@router.get("/practice/grammar/{topic_id}")
async def topic_set(topic_id: str, user: CurrentUser, session: SessionDep, clock: ClockDep) -> dict:
    level = await sets.learner_level(session, user.id)
    topic = await sets.topic_or_404(session, topic_id[:24], level)
    practice_set, items = await sets.new_set(
        session, user.id, topic.id, sets.TOPIC_SET_SIZE, "topic", clock()
    )
    await session.commit()
    return envelope(sets.set_view(practice_set, topic, items))


@router.post("/practice/grammar/{set_id}/results", dependencies=_writes)
async def set_results(
    set_id: uuid.UUID, body: ResultsBody, user: CurrentUser, session: SessionDep, clock: ClockDep
) -> dict:
    return envelope(await post_results(session, user.id, set_id, body.answers, clock()))


@router.get("/practice/vocabulary")
async def vocabulary_session(
    user: CurrentUser,
    session: SessionDep,
    clock: ClockDep,
    limit: Annotated[int, Query(ge=1, le=vocabulary.MAX_SIZE)] = vocabulary.DEFAULT_SIZE,
) -> dict:
    """Cards for one session: due words, then words seen but not due, then new words of the level."""
    return envelope(await vocabulary.session_view(session, user.id, limit, clock()))


@router.post("/practice/vocabulary/results", dependencies=_writes)
async def vocabulary_results(
    body: VocabularyResultsBody, user: CurrentUser, session: SessionDep, clock: ClockDep
) -> dict:
    return envelope(await vocabulary.post_results(session, user.id, body.answers, clock()))


@router.post("/words/{word_id}/review", dependencies=_writes)
async def word_review(
    word_id: uuid.UUID, body: WordReviewBody, user: CurrentUser, session: SessionDep, clock: ClockDep
) -> dict:
    return envelope({"item": await words.review_word(session, user.id, word_id, body.result, clock())})
