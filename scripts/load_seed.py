"""Load-test learners in the development database (docs/hardening-v1.md). Refused in prod.

    uv run python -m scripts.load_seed --users 500 --ttl-s 7200   # create or refresh, write tokens
    uv run python -m scripts.load_seed --cleanup                  # delete them, their runs and recordings

Learners are marked by a linked identity of their own provider, `load` (subject `load-NNNN`), which no
sign-in accepts, and get a granted recording consent and a promo Plus entitlement so the free daily quota
never refuses them.
"""

import argparse
import asyncio
import json
import os
import sys
import time
import uuid
from collections.abc import Sequence
from datetime import datetime, timedelta
from pathlib import Path

from sqlalchemy import delete, func, make_url, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.clock import Clock, system_clock
from app.core.config import Settings, get_settings
from app.core.db import make_engine, make_sessionmaker
from app.main import create_app  # noqa: F401  (imports every module, so all tables are registered)
from app.modules.assessment.models import QUEUED, RUNNING, Assessment
from app.modules.billing.models import PROMO, CheckoutOrder, Entitlement
from app.modules.consent.models import GRANTED, Consent
from app.modules.consent.service import latest_consent
from app.modules.consent.texts import current_text
from app.modules.identity.models import AuthIdentity, User
from app.modules.identity.tokens import AccessTokens
from app.modules.mission.runs import MissionRun
from app.modules.speech.audio_store import AudioStore, LocalAudioStore

LOAD_PROVIDER = "load"
MAX_LEARNERS = 9999
MAX_TTL_S = 24 * 60 * 60
DEFAULT_TTL_S = 2 * 60 * 60
PLUS_FOR = timedelta(days=2)
ADULT_BIRTH_YEAR = 1990
DEFAULT_OUT = Path("var/loadtest/tokens.json")
POLL_S = 2.0


def load_account(n: int) -> str:
    if not 1 <= n <= MAX_LEARNERS:
        raise ValueError(f"load learners are numbered 1..{MAX_LEARNERS}")
    return f"load-{n:04d}"


LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}


def refuse_prod(settings: Settings) -> None:
    if settings.env == "prod":
        raise SystemExit("load_seed is refused in prod")


def refuse_remote_database(database_url: str, allow_remote: bool) -> None:
    """A second guard besides UYREN_ENV: only a database on this machine, unless explicitly overridden."""
    host = make_url(database_url).host
    if host not in LOCAL_HOSTS and not allow_remote:
        raise SystemExit(
            f"The database host {host!r} is not local; pass --i-know-this-is-not-prod to seed it anyway"
        )


async def _learner(session: AsyncSession, account: str) -> User:
    user = await session.scalar(
        select(User)
        .join(AuthIdentity, AuthIdentity.user_id == User.id)
        .where(
            AuthIdentity.provider == LOAD_PROVIDER, AuthIdentity.subject == account, User.deleted_at.is_(None)
        )
    )
    if user is None:
        user = User()
        session.add(user)
        await session.flush()
        session.add(AuthIdentity(user_id=user.id, provider=LOAD_PROVIDER, subject=account))
        await session.flush()
    return user


async def _grant_consent(session: AsyncSession, user_id: uuid.UUID, now: datetime) -> None:
    latest = await latest_consent(session, user_id)
    if latest is not None and latest.status == GRANTED:
        return
    session.add(
        Consent(
            user_id=user_id,
            version=current_text().version,
            birth_year=ADULT_BIRTH_YEAR,
            status=GRANTED,
            accepted_at=now,
        )
    )


async def _grant_plus(session: AsyncSession, user_id: uuid.UUID, now: datetime) -> None:
    expires = now + PLUS_FOR
    await session.execute(
        insert(Entitlement)
        .values(
            user_id=user_id,
            source=PROMO,
            product="plus_month",
            external_id=f"loadtest:{user_id}",
            starts_at=now,
            expires_at=expires,
            created_at=now,
            updated_at=now,
        )
        .on_conflict_do_update(
            constraint="uq_entitlements_source_external",
            set_={"expires_at": func.greatest(Entitlement.expires_at, expires), "updated_at": now},
        )
    )


async def seed(sessionmaker: async_sessionmaker[AsyncSession], users: int, now: datetime) -> list[uuid.UUID]:
    """Creates or refreshes learners 1..`users`; returns their ids in order. Safe to run again."""
    ids: list[uuid.UUID] = []
    async with sessionmaker() as session:
        for n in range(1, users + 1):
            user = await _learner(session, load_account(n))
            await _grant_consent(session, user.id, now)
            await _grant_plus(session, user.id, now)
            ids.append(user.id)
        await session.commit()
    return ids


def mint_tokens(settings: Settings, user_ids: Sequence[uuid.UUID], ttl_s: int, clock: Clock) -> list[str]:
    """Access tokens valid for `ttl_s`, for this run only; the app's own token TTL is untouched."""
    if not 1 <= ttl_s <= MAX_TTL_S:
        raise ValueError(f"--ttl-s must be within 1..{MAX_TTL_S}")
    issuer = AccessTokens(settings.model_copy(update={"access_token_ttl_s": ttl_s}), clock)
    return [issuer.issue(user_id) for user_id in user_ids]


def write_tokens(path: Path, tokens: list[str], now: datetime, ttl_s: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    body = {"created_at": now.isoformat(), "expires_at": (now + timedelta(seconds=ttl_s)).isoformat()}
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w") as out:
        json.dump({**body, "tokens": tokens}, out)
    path.chmod(0o600)


async def _load_learners(session: AsyncSession) -> list[uuid.UUID]:
    rows = await session.scalars(select(AuthIdentity.user_id).where(AuthIdentity.provider == LOAD_PROVIDER))
    return list(rows.all())


async def _open_assessments(session: AsyncSession, user_ids: list[uuid.UUID]) -> int:
    return await session.scalar(
        select(func.count())
        .select_from(Assessment)
        .join(MissionRun, MissionRun.id == Assessment.run_id)
        .where(MissionRun.user_id.in_(user_ids), Assessment.status.in_((QUEUED, RUNNING)))
    )


async def _wait_for_grading(
    sessionmaker: async_sessionmaker[AsyncSession], ids: list[uuid.UUID], wait_s: float
):
    deadline = time.monotonic() + wait_s
    while True:
        async with sessionmaker() as session:
            open_now = await _open_assessments(session, ids)
        if open_now == 0 or time.monotonic() >= deadline:
            return open_now
        await asyncio.sleep(POLL_S)


async def cleanup(
    sessionmaker: async_sessionmaker[AsyncSession], audio: AudioStore, tokens_path: Path, wait_s: float
) -> int:
    """Deletes only load learners (the `load` identity), with their runs' recordings; returns how many."""
    async with sessionmaker() as session:
        ids = await _load_learners(session)
    if ids:
        still_open = await _wait_for_grading(sessionmaker, ids, wait_s)
        if still_open:
            print(f"{still_open} assessments still open; deleting anyway")  # noqa: T201
        async with sessionmaker() as session:
            run_ids = (await session.scalars(select(MissionRun.id).where(MissionRun.user_id.in_(ids)))).all()
            for run_id in run_ids:
                await audio.delete_run(run_id)
            await session.execute(delete(CheckoutOrder).where(CheckoutOrder.user_id.in_(ids)))
            await session.execute(delete(User).where(User.id.in_(ids)))  # everything else cascades
            await session.commit()
    await asyncio.to_thread(tokens_path.unlink, missing_ok=True)
    return len(ids)


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--users", type=int, default=500)
    parser.add_argument("--ttl-s", type=int, default=DEFAULT_TTL_S)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--cleanup", action="store_true")
    parser.add_argument("--wait-s", type=float, default=120, help="cleanup: wait this long for grading")
    parser.add_argument(
        "--i-know-this-is-not-prod",
        dest="allow_remote",
        action="store_true",
        help="allow a database that is not on this machine (a shared staging database)",
    )
    return parser.parse_args(argv)


async def _main(args: argparse.Namespace) -> None:
    settings = get_settings()
    refuse_prod(settings)
    refuse_remote_database(settings.database_url, args.allow_remote)
    engine = make_engine(settings.database_url)
    sessionmaker = make_sessionmaker(engine)
    try:
        if args.cleanup:
            audio = LocalAudioStore(Path(settings.audio_dir))
            deleted = await cleanup(sessionmaker, audio, args.out, args.wait_s)
            print(f"Deleted {deleted} load-test learners")  # noqa: T201
            return
        now = system_clock()
        ids = await seed(sessionmaker, args.users, now)
        write_tokens(args.out, mint_tokens(settings, ids, args.ttl_s, system_clock), now, args.ttl_s)
        print(f"{len(ids)} load-test learners ready; tokens in {args.out}")  # noqa: T201
    finally:
        await engine.dispose()


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    if not 1 <= args.users <= MAX_LEARNERS:
        raise SystemExit(f"--users must be within 1..{MAX_LEARNERS}")
    asyncio.run(_main(args))
    return 0


if __name__ == "__main__":
    sys.exit(main())
