"""VIP learners: every set and mission of every level opens at once, a level may be chosen at any time and the
level check has no daily limit (docs/daily-sets-v1.md, "VIP"). The list is private: this flag lives only in
the server's database and is changed only by this script.

    uv run python -m scripts.vip <user id>          # make VIP
    uv run python -m scripts.vip <user id> --off    # back to their plan
    uv run python -m scripts.vip list
    uv run python -m scripts.vip find <name>        # user ids of learners whose name holds <name>

Learners can also be made VIP from Firebase (docs/remote-config-v1.md); that list is separate, and `list` and
`--off` here do not see or change it.

The flag is never set through the API. Changes are refused against a database that is not on this machine
unless `--i-know-this-is-not-prod` is given (on the server, run it inside the api container with the flag).
"""

import argparse
import asyncio
import uuid
from collections.abc import Sequence

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.db import make_engine, make_sessionmaker
from app.main import create_app  # noqa: F401  (imports every module, so all tables are registered)
from app.modules.identity.models import User
from app.modules.profile.models import LearnerProfile
from scripts.beta import refuse_remote_writes

LIST, FIND = "list", "find"
FOUND_MAX = 20


def _user(value: str) -> str:
    if value not in (LIST, FIND):
        try:
            uuid.UUID(value)
        except ValueError as error:
            raise argparse.ArgumentTypeError(f"{value!r} is not a user id") from error
    return value


def parse_args(argv: Sequence[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m scripts.vip")
    parser.add_argument("user", type=_user, help="a learner's user id, `list` or `find`")
    parser.add_argument("name", nargs="?", help="with `find`: part of the learner's name")
    parser.add_argument("--off", action="store_true", help="take the flag away")
    parser.add_argument("--i-know-this-is-not-prod", dest="allow_remote", action="store_true")
    args = parser.parse_args(argv)
    if args.user == FIND and not (args.name or "").strip():
        parser.error("`find` needs part of a name")
    return args


async def set_vip(sessionmaker: async_sessionmaker[AsyncSession], user_id: uuid.UUID, on: bool) -> bool:
    """False when there is no such live learner."""
    async with sessionmaker() as session:
        result = await session.execute(
            update(User)
            .where(User.id == user_id, User.deleted_at.is_(None))
            .values(vip=on)
            .returning(User.id)
        )
        changed = result.scalar_one_or_none() is not None
        await session.commit()
    return changed


async def vip_ids(sessionmaker: async_sessionmaker[AsyncSession]) -> list[uuid.UUID]:
    async with sessionmaker() as session:
        return list(
            (await session.scalars(select(User.id).where(User.vip.is_(True)).order_by(User.id))).all()
        )


async def find_learners(
    sessionmaker: async_sessionmaker[AsyncSession], name: str
) -> list[tuple[uuid.UUID, str, bool]]:
    """Live learners whose profile name holds `name` (any case): id, name, VIP."""
    async with sessionmaker() as session:
        rows = await session.execute(
            select(User.id, LearnerProfile.display_name, User.vip)
            .join(LearnerProfile, LearnerProfile.user_id == User.id)
            .where(
                User.deleted_at.is_(None),
                LearnerProfile.display_name.icontains(name.strip(), autoescape=True),
            )
            .order_by(LearnerProfile.display_name, User.id)
            .limit(FOUND_MAX)
        )
        return [(row.id, row.display_name, row.vip) for row in rows]


async def main(args: argparse.Namespace) -> None:
    settings = get_settings()
    engine = make_engine(settings.database_url)
    sessionmaker = make_sessionmaker(engine)
    try:
        if args.user == LIST:
            for user_id in await vip_ids(sessionmaker):
                print(user_id)
            return
        if args.user == FIND:
            for user_id, name, vip in await find_learners(sessionmaker, args.name):
                print(f"{user_id}  {name}{'  (VIP)' if vip else ''}")
            return
        refuse_remote_writes(settings.database_url, args.allow_remote)
        user_id = uuid.UUID(args.user)
        if not await set_vip(sessionmaker, user_id, on=not args.off):
            raise SystemExit(f"No live learner {user_id}")
        print(f"{user_id}: VIP {'off' if args.off else 'on'}")
    finally:
        await engine.dispose()


if __name__ == "__main__":
    import sys

    asyncio.run(main(parse_args(sys.argv[1:])))
