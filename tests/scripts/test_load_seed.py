import json
from datetime import timedelta

import pytest
from sqlalchemy import func, select

from app.modules.billing.entitlements import active_plus
from app.modules.consent.models import GRANTED, Consent
from app.modules.consent.service import consent_status
from app.modules.identity.models import AuthIdentity, User
from app.modules.identity.tokens import AccessTokens
from app.modules.mission.runs import MissionRun
from scripts.load_seed import (
    MAX_TTL_S,
    cleanup,
    load_account,
    mint_tokens,
    refuse_prod,
    refuse_remote_database,
    seed,
    write_tokens,
)
from tests.assessment.helpers import GOOD, finished_run, signed_in


def test_load_accounts_are_numbered_within_the_range():
    assert load_account(1) == "load-0001" and load_account(9999) == "load-9999"
    for bad in (0, 10_000):
        with pytest.raises(ValueError):
            load_account(bad)


def test_the_seed_is_refused_in_prod(settings):
    with pytest.raises(SystemExit, match="prod"):
        refuse_prod(settings.model_copy(update={"env": "prod"}))
    refuse_prod(settings)


async def test_seed_creates_ready_learners_and_is_idempotent(app, clock):
    first = await seed(app.state.sessionmaker, 3, clock())
    again = await seed(app.state.sessionmaker, 3, clock() + timedelta(hours=1))

    assert first == again and len(first) == 3
    async with app.state.sessionmaker() as session:
        accounts = (
            await session.scalars(
                select(AuthIdentity.subject)
                .where(AuthIdentity.provider == "load")
                .order_by(AuthIdentity.subject)
            )
        ).all()
        consents = await session.scalar(select(func.count()).select_from(Consent))
        for user_id in first:
            assert (await consent_status(session, user_id)).status == GRANTED
            plus = await active_plus(session, user_id, clock() + timedelta(days=1))
            assert plus is not None and plus.source == "promo"
    assert accounts == [load_account(1), load_account(2), load_account(3)]
    assert consents == 3  # not granted twice


async def test_tokens_are_minted_with_the_requested_ttl_only(app, settings, clock, tmp_path):
    [user_id] = await seed(app.state.sessionmaker, 1, clock())

    tokens = mint_tokens(settings, [user_id], ttl_s=7200, clock=clock)
    out = tmp_path / "loadtest" / "tokens.json"
    write_tokens(out, tokens, clock(), 7200)

    assert AccessTokens(settings, clock).decode(tokens[0]) == user_id
    clock.advance(seconds=settings.access_token_ttl_s + 60)
    assert AccessTokens(settings, clock).decode(tokens[0]) == user_id  # outlives the app's own TTL
    saved = json.loads(out.read_text())
    assert saved["tokens"] == tokens and out.stat().st_mode & 0o777 == 0o600
    with pytest.raises(ValueError):
        mint_tokens(settings, [user_id], ttl_s=MAX_TTL_S + 1, clock=clock)


async def test_cleanup_deletes_only_load_learners_with_their_runs_and_audio(app, client, clock, tmp_path):
    real_user, _ = await signed_in(client)
    [load_user] = await seed(app.state.sessionmaker, 1, clock())
    load_run = await finished_run(app, load_user, GOOD)
    real_run = await finished_run(app, real_user, GOOD)
    tokens = tmp_path / "tokens.json"
    tokens.write_text("{}")

    deleted = await cleanup(app.state.sessionmaker, app.state.audio_store, tokens, wait_s=0)

    assert deleted == 1 and not tokens.exists()
    async with app.state.sessionmaker() as session:
        assert await session.get(User, load_user) is None
        assert await session.get(User, real_user) is not None
        runs = (await session.scalars(select(MissionRun.id))).all()
    assert runs == [real_run]
    with pytest.raises(FileNotFoundError):
        await app.state.audio_store.read(f"runs/{load_run}/turn-01.wav")
    assert await app.state.audio_store.read(f"runs/{real_run}/turn-01.wav") == b"RIFF"


@pytest.mark.parametrize(
    "url",
    [
        "postgresql+asyncpg://uyren:uyren@localhost:5441/uyren",
        "postgresql+asyncpg://uyren:uyren@127.0.0.1:5441/uyren",
        "postgresql+asyncpg://uyren:uyren@[::1]:5441/uyren",
    ],
)
def test_a_local_database_is_accepted(url):
    refuse_remote_database(url, allow_remote=False)


def test_a_remote_database_needs_the_explicit_flag():
    remote = "postgresql+asyncpg://uyren:secret@db.example.kz:5432/uyren"

    with pytest.raises(SystemExit, match="--i-know-this-is-not-prod"):
        refuse_remote_database(remote, allow_remote=False)
    refuse_remote_database(remote, allow_remote=True)
