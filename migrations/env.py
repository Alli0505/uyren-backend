"""Alembic environment: runs migrations with the async engine against UYREN_DATABASE_URL."""

import asyncio

from alembic import context
from sqlalchemy.engine import Connection

from app.core.config import DatabaseOnlySettings
from app.core.db import Base, make_engine
from app.modules.assessment import models as _assessment  # noqa: F401
from app.modules.beta import models as _beta  # noqa: F401
from app.modules.billing import models as _billing  # noqa: F401
from app.modules.comprehension import models as _comprehension  # noqa: F401
from app.modules.consent import models as _consent  # noqa: F401
from app.modules.content import models as _content  # noqa: F401
from app.modules.content import writing_models as _content_writing  # noqa: F401
from app.modules.curriculum import models as _curriculum  # noqa: F401
from app.modules.identity import models as _identity  # noqa: F401
from app.modules.library import models as _library  # noqa: F401
from app.modules.mission import runs as _runs  # noqa: F401
from app.modules.placement import models as _placement  # noqa: F401
from app.modules.practice import models as _practice  # noqa: F401
from app.modules.profile import models as _profile  # noqa: F401
from app.modules.reminders import models as _reminders  # noqa: F401
from app.modules.remote import models as _remote  # noqa: F401
from app.modules.review import models as _review  # noqa: F401
from app.modules.writing import models as _writing  # noqa: F401

target_metadata = Base.metadata


def _run(connection: Connection) -> None:
    context.configure(connection=connection, target_metadata=target_metadata, compare_type=True)
    with context.begin_transaction():
        context.run_migrations()


async def _run_async() -> None:
    engine = make_engine(DatabaseOnlySettings().database_url)
    async with engine.connect() as connection:
        await connection.run_sync(_run)
    await engine.dispose()


asyncio.run(_run_async())
