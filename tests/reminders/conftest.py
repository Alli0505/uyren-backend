"""Reminder tests move the clock by days. Tokens carry `iat`, which PyJWT checks against real time, so the
clock starts months before today. 14:00 UTC is 19:00 in Almaty, the default reminder hour."""

from datetime import UTC, datetime

import pytest

from tests.conftest import MovableClock


@pytest.fixture
def clock() -> MovableClock:
    return MovableClock(now=datetime(2026, 6, 10, 14, 0, tzinfo=UTC))
