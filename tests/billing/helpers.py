"""Builds runs and entitlements at given moments, for quota and status tests."""

import uuid
from datetime import datetime, timedelta

from sqlalchemy import update

from app.modules.billing.models import Entitlement
from app.modules.content.sync import sync_speaking
from app.modules.mission.runs import MissionRun, TurnRecord, record_finish, record_start, record_turn
from tests.content.fixtures import task
from tests.content.test_sync import StubClient

TASKS = ("S-A1-PL-01", "S-A1-PL-02")


async def seed_tasks(app) -> None:
    async with app.state.sessionmaker() as session:
        await sync_speaking(
            session, StubClient("s1", [task(t, title_en=t) for t in TASKS]), now=app.state.clock()
        )


async def run_at(app, user_id, when: datetime, task_id=TASKS[0], spoke=True, finished=False) -> uuid.UUID:
    async with app.state.sessionmaker() as session:
        run_id = await record_start(session, user_id, None, task_id, now=when)
        if spoke:  # what the mission socket's first-turn claim does
            await session.execute(update(MissionRun).where(MissionRun.id == run_id).values(counted_at=when))
            record = TurnRecord(1, "p1", "Hello there my friend", {"en": 1.0}, False, True, 2000)
            await record_turn(session, run_id, record, None, now=when)
        if finished:
            await record_finish(session, run_id, 1, ["p1"], 3, now=when)
    return run_id


async def grant_plus(app, user_id, now: datetime, days=30, source="promo", product="plus_month") -> None:
    async with app.state.sessionmaker() as session:
        session.add(
            Entitlement(
                user_id=user_id,
                source=source,
                product=product,
                external_id=str(uuid.uuid4()),
                starts_at=now - timedelta(days=1),
                expires_at=now + timedelta(days=days),
                created_at=now,
                updated_at=now,
            )
        )
        await session.commit()
