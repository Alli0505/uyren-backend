"""Shared fixtures: a real Postgres test database, fake Redis, a fake OTP sender and a movable clock."""

import os
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

import pytest
from fakeredis import FakeAsyncRedis
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

from app.core.config import Settings
from app.core.db import Base, make_engine
from app.main import create_app

TEST_DB_URL = os.environ.get(
    "UYREN_TEST_DATABASE_URL", "postgresql+asyncpg://uyren:uyren@localhost:5441/uyren_test"
)


@dataclass
class FakeSender:
    sent: list[tuple[str, str, str]] = field(default_factory=list)

    async def send(self, phone: str, code: str, purpose: str) -> None:
        self.sent.append((phone, code, purpose))

    def last_code(self, phone: str) -> str:
        return next(code for p, code, _ in reversed(self.sent) if p == phone)


@dataclass
class MovableClock:
    now: datetime = field(default_factory=lambda: datetime(2026, 11, 18, 9, 0, tzinfo=UTC))

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **delta: float) -> None:
        self.now = self.now + timedelta(**delta)


@pytest.fixture
def settings(tmp_path) -> Settings:
    return Settings(
        _env_file=None,
        env="test",
        database_url=TEST_DB_URL,
        jwt_secret="test-jwt-secret-that-is-long-enough-123",
        otp_pepper="test-pepper",
        audio_dir=str(tmp_path / "audio"),
    )


@pytest.fixture(scope="session")
async def _schema() -> AsyncIterator[None]:
    engine = make_engine(TEST_DB_URL)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    yield
    await engine.dispose()


@pytest.fixture
def sender() -> FakeSender:
    return FakeSender()


@pytest.fixture
def clock() -> MovableClock:
    return MovableClock()


@pytest.fixture
def redis() -> FakeAsyncRedis:
    return FakeAsyncRedis(decode_responses=True)


@dataclass
class FakeQueue:
    enqueued: list = field(default_factory=list)
    writing: list = field(default_factory=list)

    async def enqueue(self, run_id, retry_tag=None) -> None:
        self.enqueued.append(run_id)

    async def enqueue_purge(self, user_id, retry_tag=None) -> None:
        self.enqueued.append(user_id)

    async def enqueue_writing(self, attempt_id, retry_tag=None) -> None:
        self.writing.append(attempt_id)


@pytest.fixture
async def app(_schema, settings, sender, clock, redis):
    application = create_app(
        settings, redis=redis, sender=sender, clock=clock, grading_queue=FakeQueue(), purge_queue=FakeQueue()
    )
    yield application
    engine = application.state.engine
    async with engine.begin() as conn:
        tables = ", ".join(t.name for t in reversed(Base.metadata.sorted_tables))
        await conn.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))
    await engine.dispose()


@pytest.fixture
async def client(app) -> AsyncIterator[AsyncClient]:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c
