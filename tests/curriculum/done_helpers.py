"""Marks path missions done, of any kind, at a chosen moment."""

import uuid
from datetime import datetime

from sqlalchemy import update

from app.modules.comprehension.models import ComprehensionRun
from app.modules.curriculum import service
from app.modules.curriculum.models import Mission
from app.modules.identity.models import User
from app.modules.mission.runs import record_finish, record_start
from tests.billing.helpers import grant_plus
from tests.sign_in import tokens_for
from tests.writing.helpers import graded_attempt


async def learner(client, account: str | None = None) -> tuple[uuid.UUID, dict[str, str]]:
    data = await (tokens_for(client, account) if account else tokens_for(client))
    return uuid.UUID(data["user"]["id"]), {"Authorization": f"Bearer {data['access_token']}"}


async def done(app, user_id: uuid.UUID, mission: Mission, when: datetime | None = None, total: float = 4.0):
    """Finishes `mission` for the learner at `when` (the app clock by default)."""
    when = when or app.state.clock()
    if mission.kind in ("task", "checkpoint"):
        async with app.state.sessionmaker() as session:
            run_id = await record_start(session, user_id, mission.id, mission.tilmate_task_id, now=when)
            await record_finish(session, run_id, turns=1, covered=["p1"], total=3, now=when)
        return
    if mission.kind == "writing":
        days_ago = 0
        await graded_attempt(
            app,
            user_id,
            task_id=mission.writing_task_id,
            total=total,
            days_ago=days_ago,
            counted_at=when,
            created_at=when,
            updated_at=when,
            graded_at=when,
        )
        return
    async with app.state.sessionmaker() as session:
        session.add(
            ComprehensionRun(
                user_id=user_id,
                source=mission.kind,
                item_id=mission.library_id,
                mission_id=mission.id,
                answers={},
                correct=3,
                total=4,
                item_hash=f"h-{mission.library_id}",
                finished_at=when,
            )
        )
        await session.commit()


async def done_all(app, user_id: uuid.UUID, missions: list[Mission], when: datetime | None = None) -> None:
    for mission in missions:
        await done(app, user_id, mission, when)


async def make_vip(app, user_id: uuid.UUID) -> None:
    async with app.state.sessionmaker() as session:
        await session.execute(update(User).where(User.id == user_id).values(vip=True))
        await session.commit()


def without_day_rule(monkeypatch) -> None:
    """Sets open as soon as the one before is passed (no one-set-a-day wait), for tests of the path's own
    order. VIP no longer suits them: it opens every set and mission at once."""
    original = service.set_lock

    def set_lock(position, has_done, reachable, access, _passed_today):
        return original(position, has_done, reachable, access, False)

    monkeypatch.setattr(service, "set_lock", set_lock)


async def make_ordered(app, user_id: uuid.UUID, monkeypatch) -> None:
    """The learner has Plus, without the one-set-a-day wait: sets and missions open strictly in order."""
    await grant_plus(app, user_id, app.state.clock())
    without_day_rule(monkeypatch)


async def ordered_learner(app, client, monkeypatch) -> tuple[uuid.UUID, dict[str, str]]:
    """A learner whose sets open in order, each as soon as the one before is passed."""
    user_id, auth = await learner(client)
    await make_ordered(app, user_id, monkeypatch)
    return user_id, auth
