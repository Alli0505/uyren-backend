"""Practice admin (docs/practice-v1.md).

uv run python -m scripts.practice backfill-words   # once at launch: past report words → learners' lists
"""

import asyncio
import sys

from app.core.clock import system_clock
from app.core.config import get_settings
from app.core.db import make_engine, make_sessionmaker
from app.main import create_app  # noqa: F401  (imports every module, so all tables are registered)
from app.modules.practice.backfill import backfill_words


async def main(command: str) -> int:
    if command != "backfill-words":
        print(__doc__)
        return 2
    engine = make_engine(get_settings().database_url)
    try:
        async with make_sessionmaker(engine)() as session:
            added = await backfill_words(session, system_clock())
    finally:
        await engine.dispose()
    print(f"added {added} words")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else "")))
