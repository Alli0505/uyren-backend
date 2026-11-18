"""Builds a finished run with stored turns, for pipeline and API tests."""

import uuid

from app.modules.content.sync import sync_speaking
from app.modules.mission.runs import TurnRecord, record_finish, record_start, record_turn
from tests.content.fixtures import task
from tests.content.test_sync import StubClient

PHONE = "+77011234567"


async def signed_in(client, sender, phone=PHONE):
    await client.post("/v1/auth/otp/request", json={"phone": phone})
    data = (
        await client.post("/v1/auth/otp/verify", json={"phone": phone, "code": sender.last_code(phone)})
    ).json()["data"]
    return uuid.UUID(data["user"]["id"]), {"Authorization": f"Bearer {data['access_token']}"}


async def finished_run(app, user_id, turns, store_audio=True):
    """`turns`: list of (text, languages, rescue, covered, duration_ms)."""
    async with app.state.sessionmaker() as session:
        await sync_speaking(
            session, StubClient("s1", [task("S-A1-PL-01", title_en="At the café")]), now=app.state.clock()
        )
        run_id = await record_start(session, user_id, None, "S-A1-PL-01", now=app.state.clock())
        for i, (text, languages, rescue, covered, ms) in enumerate(turns, start=1):
            key = await app.state.audio_store.save_turn(run_id, i, b"RIFF") if store_audio else None
            record = TurnRecord(i, f"p{min(i, 3)}", text, languages, rescue, covered, ms)
            await record_turn(session, run_id, record, key, now=app.state.clock())
        covered = [f"p{i}" for i, t in enumerate(turns, start=1) if t[3]]
        await record_finish(session, run_id, len(turns), covered, 3, now=app.state.clock())
    return run_id


GOOD = [
    ("Hello, nice to meet you", {"en": 1.0}, False, True, 3000),
    ("I would like plov and green tea please", {"en": 1.0}, False, True, 5000),
    ("Can I have the bill please thank you", {"en": 1.0}, False, True, 5000),
]
