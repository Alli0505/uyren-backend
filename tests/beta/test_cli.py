"""The beta admin CLI (`python -m scripts.beta`)."""

import csv
import io
from datetime import date, timedelta

import pytest
from sqlalchemy import select

from app.modules.beta.models import Invite
from scripts.beta import export_feedback, invite_rows, parse_args, refuse_remote_writes, revoke
from tests.assessment.helpers import signed_in
from tests.beta.helpers import invite

BODY = {
    "text": "Хорошо, but slow",
    "rating": 4,
    "screen": "/mission",
    "app_version": "1.0.0+7",
    "platform": "android",
}


async def test_list_shows_codes_with_uses_and_state(app, clock):
    active = await invite(app, uses=50, note="school A")
    gone = await invite(app, uses=1)
    await revoke(app.state.sessionmaker, gone.code.lower(), clock())

    listed = {row["code"]: row for row in await invite_rows(app.state.sessionmaker, clock())}

    assert listed[active.code]["uses"] == "0/50" and listed[active.code]["state"] == "active"
    assert listed[active.code]["note"] == "school A"
    assert listed[gone.code]["state"] == "revoked"


async def test_an_expired_invite_is_listed_as_expired(app, clock):
    old = await invite(app, days=1, now=clock() - timedelta(days=2))

    listed = {row["code"]: row for row in await invite_rows(app.state.sessionmaker, clock())}

    assert listed[old.code]["state"] == "expired"


async def test_revoking_an_unknown_code_says_so(app, clock):
    assert await revoke(app.state.sessionmaker, "ZZZZZZZZ", clock()) is False


async def test_revoke_keeps_the_first_revocation_time(app, clock):
    granted = await invite(app)
    first = clock()
    await revoke(app.state.sessionmaker, granted.code, first)
    clock.advance(hours=1)

    assert await revoke(app.state.sessionmaker, granted.code, clock()) is True
    async with app.state.sessionmaker() as session:
        assert (await session.scalar(select(Invite).where(Invite.code == granted.code))).revoked_at == first


async def test_feedback_export_is_csv_without_phone_numbers(app, client, sender, clock):
    user_id, headers = await signed_in(client, sender)
    await client.post("/v1/feedback", json=BODY, headers=headers)
    out = io.StringIO()

    count = await export_feedback(app.state.sessionmaker, date(2026, 11, 18), out)
    later = await export_feedback(app.state.sessionmaker, date(2026, 11, 19), io.StringIO())

    rows = list(csv.DictReader(io.StringIO(out.getvalue())))
    assert count == 1 and later == 0
    assert rows[0]["learner"] == str(user_id) and rows[0]["text"] == "Хорошо, but slow"
    assert rows[0]["rating"] == "4" and rows[0]["platform"] == "android" and rows[0]["run_id"] == ""
    assert "+7701" not in out.getvalue()


def test_writes_to_a_remote_database_need_the_flag():
    remote = "postgresql+asyncpg://u:p@db.example.kz:5432/uyren"

    with pytest.raises(SystemExit, match="--i-know-this-is-not-prod"):
        refuse_remote_writes(remote, allow_remote=False)
    refuse_remote_writes(remote, allow_remote=True)
    refuse_remote_writes("postgresql+asyncpg://u:p@localhost:5441/uyren", allow_remote=False)


def test_arguments():
    created = parse_args(["invite", "create", "--uses", "50", "--days", "30", "--note", "school A"])
    exported = parse_args(["feedback", "export", "--since", "2026-11-20"])

    assert (created.uses, created.days, created.note) == (50, 30, "school A")
    assert exported.since == date(2026, 11, 20)
    with pytest.raises(SystemExit):
        parse_args(["invite", "create", "--uses", "0", "--days", "30"])


async def test_a_drawn_code_that_exists_is_drawn_again(app, clock, monkeypatch):
    from app.modules.beta import invites as module

    taken = await invite(app)
    draws = iter([taken.code, "ABCDEFGH"])
    monkeypatch.setattr(module, "new_code", lambda: next(draws))

    async with app.state.sessionmaker() as session:
        fresh = await module.create_invite(session, uses=1, days=1, note=None, now=clock())

    assert fresh.code == "ABCDEFGH"


async def test_creating_gives_up_when_every_draw_collides(app, clock, monkeypatch):
    from app.modules.beta import invites as module

    taken = await invite(app)
    monkeypatch.setattr(module, "new_code", lambda: taken.code)

    with pytest.raises(RuntimeError):
        async with app.state.sessionmaker() as session:
            await module.create_invite(session, uses=1, days=1, note=None, now=clock())
