"""Content admin commands until the admin web exists.

uv run python -m scripts.content sync                  # mirror tilmate tasks if the version changed
uv run python -m scripts.content draft "A1-C1 v1"      # build a draft curriculum from the mirror
uv run python -m scripts.content publish <version id>  # make a draft the live curriculum
uv run python -m scripts.content show                  # list versions and unit counts per level
uv run python -m scripts.content library [source|--force] # copy grammar/vocab/listening/reading if changed
uv run python -m scripts.content writing [--fixture|--force] # mirror tilmate writing tasks (dev: the fixture)
"""

import asyncio
import sys

from sqlalchemy import func, select

from app.core.clock import system_clock
from app.core.config import get_settings
from app.core.db import make_engine, make_sessionmaker
from app.core.errors import AppError
from app.modules.content.client import ContentUnavailable, TilmateClient
from app.modules.content.sync import SyncRefused, sync_speaking
from app.modules.content.writing_sync import load_fixture, sync_writing
from app.modules.curriculum.models import CurriculumVersion, Mission, Unit
from app.modules.curriculum.service import create_draft_from_mirror, publish
from app.modules.library.sources import SOURCES
from app.modules.library.sync import LibrarySyncRefused, sync_library, sync_source
from app.modules.mission import runs as _runs  # noqa: F401  (register tables)


async def main(command: str, arg: str | None) -> None:
    settings = get_settings()
    engine = make_engine(settings.database_url)
    sessionmaker = make_sessionmaker(engine)
    try:
        async with sessionmaker() as session:
            if command == "sync":
                client = TilmateClient.create(settings.tilmate_url)
                try:
                    result = await sync_speaking(
                        session,
                        client,
                        now=system_clock(),
                        published_only=settings.tilmate_published_only,
                        force=arg == "--force",
                    )
                finally:
                    await client.aclose()
                print(result)
            elif command == "library":
                client = TilmateClient.create(settings.tilmate_url, timeout_s=60)
                try:
                    if arg in SOURCES:
                        print(await sync_source(session, client, arg, now=system_clock(), force=True))
                    else:
                        for result in await sync_library(session, client, system_clock(), arg == "--force"):
                            print(result)
                finally:
                    await client.aclose()
            elif command == "writing":
                if arg == "--fixture":
                    print(await load_fixture(session, system_clock(), settings.tilmate_published_only))
                else:
                    client = TilmateClient.create(settings.tilmate_url, timeout_s=60)
                    try:
                        print(
                            await sync_writing(
                                session,
                                client,
                                now=system_clock(),
                                published_only=settings.tilmate_published_only,
                                force=arg == "--force",
                            )
                        )
                    finally:
                        await client.aclose()
            elif command == "draft":
                version = await create_draft_from_mirror(session, label=arg or "draft", now=system_clock())
                print(f"draft version {version.id} ({version.label})")
            elif command == "publish" and arg and arg.isdigit():
                await publish(session, int(arg), now=system_clock())
                print(f"published version {arg}")
            elif command == "show":
                for v in (
                    await session.scalars(select(CurriculumVersion).order_by(CurriculumVersion.id))
                ).all():
                    counts = (
                        await session.execute(
                            select(Unit.level, func.count(func.distinct(Unit.id)), func.count(Mission.id))
                            .join(Mission, Mission.unit_id == Unit.id)
                            .where(Unit.version_id == v.id)
                            .group_by(Unit.level)
                            .order_by(Unit.level)
                        )
                    ).all()
                    summary = ", ".join(f"{lv}: {u} units / {m} missions" for lv, u, m in counts)
                    print(f"{v.id} {v.status:9} {v.label} — {summary}")
            else:
                print(__doc__)
    finally:
        await engine.dispose()


if __name__ == "__main__":
    try:
        asyncio.run(
            main(sys.argv[1] if len(sys.argv) > 1 else "", sys.argv[2] if len(sys.argv) > 2 else None)
        )
    except (AppError, SyncRefused, LibrarySyncRefused, ContentUnavailable) as exc:
        sys.exit(f"refused: {getattr(exc, 'message', exc)}")
