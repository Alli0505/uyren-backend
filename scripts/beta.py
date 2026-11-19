"""Closed beta admin (docs/beta-v1.md).

    uv run python -m scripts.beta invite create --uses 50 --days 30 [--note "school A"]
    uv run python -m scripts.beta invite list
    uv run python -m scripts.beta invite revoke CODE
    uv run python -m scripts.beta feedback export --since 2026-11-20 > feedback.csv

Writes (create, revoke) are refused against a database that is not on this machine unless
`--i-know-this-is-not-prod` is given (on the server, run it inside the api container with the flag).
"""

import argparse
import asyncio
import csv
import sys
from collections.abc import Sequence
from datetime import UTC, date, datetime, time
from typing import TextIO

from sqlalchemy import make_url, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.clock import system_clock
from app.core.config import get_settings
from app.core.db import make_engine, make_sessionmaker
from app.main import create_app  # noqa: F401  (imports every module, so all tables are registered)
from app.modules.beta.invites import create_invite, invite_state, normalize_code
from app.modules.beta.models import Feedback, Invite
from app.modules.identity.models import User

LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}
EXPORT_COLUMNS = ("created_at", "learner", "rating", "screen", "app_version", "platform", "run_id", "text")
WRITES = {("invite", "create"), ("invite", "revoke")}


def refuse_remote_writes(database_url: str, allow_remote: bool) -> None:
    host = make_url(database_url).host
    if host not in LOCAL_HOSTS and not allow_remote:
        raise SystemExit(
            f"The database host {host!r} is not local; pass --i-know-this-is-not-prod to change it"
        )


async def invite_rows(sessionmaker: async_sessionmaker[AsyncSession], now: datetime) -> list[dict[str, str]]:
    async with sessionmaker() as session:
        invites = (await session.scalars(select(Invite).order_by(Invite.created_at.desc()))).all()
    return [
        {
            "code": i.code,
            "uses": f"{i.uses}/{i.max_uses}",
            "state": invite_state(i, now),
            "expires": i.expires_at.date().isoformat(),
            "note": i.note or "",
        }
        for i in invites
    ]


async def revoke(sessionmaker: async_sessionmaker[AsyncSession], code: str, now: datetime) -> bool:
    """False when no such code. Revoking again keeps the first time."""
    async with sessionmaker() as session:
        invite = await session.scalar(select(Invite).where(Invite.code == normalize_code(code)))
        if invite is None:
            return False
        invite.revoked_at = invite.revoked_at or now
        await session.commit()
    return True


async def export_feedback(sessionmaker: async_sessionmaker[AsyncSession], since: date, out: TextIO) -> int:
    """Feedback from `since` (UTC midnight) on, oldest first, as CSV; the learner is an opaque account id.
    Learners who deleted their account are left out (their feedback is erased by the purge soon after)."""
    start = datetime.combine(since, time(), tzinfo=UTC)
    async with sessionmaker() as session:
        rows = (
            await session.scalars(
                select(Feedback)
                .join(User, User.id == Feedback.user_id)
                .where(Feedback.created_at >= start, User.deleted_at.is_(None))
                .order_by(Feedback.created_at)
            )
        ).all()
    writer = csv.writer(out)
    writer.writerow(EXPORT_COLUMNS)
    for f in rows:
        rating = "" if f.rating is None else f.rating
        run_id = "" if f.run_id is None else f.run_id
        cells = (
            f.created_at.isoformat(),
            f.user_id,
            rating,
            f.screen,
            f.app_version,
            f.platform,
            run_id,
            f.text,
        )
        writer.writerow([_cell(c) for c in cells])
    return len(rows)


MAX_USES = 10_000
MAX_DAYS = 365
MAX_NOTE = 200  # the column's length
FORMULA_STARTS = ("=", "+", "-", "@", "\t", "\r")


def _bounded(top: int):
    def parse(raw: str) -> int:
        value = int(raw)
        if not 1 <= value <= top:
            raise argparse.ArgumentTypeError(f"must be within 1..{top}")
        return value

    return parse


def _note(raw: str) -> str:
    if len(raw) > MAX_NOTE:
        raise argparse.ArgumentTypeError(f"at most {MAX_NOTE} characters")
    return raw


def _cell(value: object) -> object:
    """A spreadsheet runs a cell starting with = + - @ (or a tab/CR) as a formula: the apostrophe stops it."""
    if isinstance(value, str) and value.startswith(FORMULA_STARTS):
        return "'" + value
    return value


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--i-know-this-is-not-prod", dest="allow_remote", action="store_true")
    area = parser.add_subparsers(dest="area", required=True)
    invite = area.add_parser("invite").add_subparsers(dest="action", required=True)
    create = invite.add_parser("create")
    create.add_argument("--uses", type=_bounded(MAX_USES), required=True)
    create.add_argument("--days", type=_bounded(MAX_DAYS), required=True)
    create.add_argument("--note", type=_note, default=None)
    invite.add_parser("list")
    invite.add_parser("revoke").add_argument("code")
    feedback = area.add_parser("feedback").add_subparsers(dest="action", required=True)
    feedback.add_parser("export").add_argument("--since", type=date.fromisoformat, required=True)
    return parser.parse_args(argv)


async def _run(args: argparse.Namespace) -> int:
    settings = get_settings()
    if (args.area, args.action) in WRITES:
        refuse_remote_writes(settings.database_url, args.allow_remote)
    engine = make_engine(settings.database_url)
    sessionmaker = make_sessionmaker(engine)
    now = system_clock()
    try:
        if args.action == "create":
            async with sessionmaker() as session:
                created = await create_invite(session, args.uses, args.days, args.note, now)
            print(created.code)  # noqa: T201
        elif args.action == "list":
            for row in await invite_rows(sessionmaker, now):
                print("\t".join(row.values()))  # noqa: T201
        elif args.action == "revoke":
            if not await revoke(sessionmaker, args.code, now):
                print(f"No invite {args.code}", file=sys.stderr)  # noqa: T201
                return 1
        else:
            count = await export_feedback(sessionmaker, args.since, sys.stdout)
            print(f"{count} feedback rows", file=sys.stderr)  # noqa: T201
    finally:
        await engine.dispose()
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    return asyncio.run(_run(parse_args(argv)))


if __name__ == "__main__":
    sys.exit(main())
