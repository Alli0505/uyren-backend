"""Practice endpoints (docs/practice-v1.md). Never counted against the daily mission; no Plus needed."""

from fastapi import APIRouter

from app.core.deps import ClockDep, SessionDep
from app.core.errors import envelope
from app.modules.identity.deps import CurrentUser
from app.modules.practice import sets

router = APIRouter(prefix="/v1", tags=["practice"])


@router.get("/practice/grammar/{topic_id}")
async def topic_set(topic_id: str, user: CurrentUser, session: SessionDep, clock: ClockDep) -> dict:
    level = await sets.learner_level(session, user.id)
    topic = await sets.topic_or_404(session, topic_id[:24], level)
    practice_set, items = await sets.new_set(
        session, user.id, topic.id, sets.TOPIC_SET_SIZE, "topic", clock()
    )
    await session.commit()
    return envelope(sets.set_view(practice_set, topic, items))
