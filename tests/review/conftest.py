"""Review tests move the clock by days. Tokens carry `iat`, which PyJWT checks against real time, so the
clock starts months before today and never passes it."""

from datetime import UTC, datetime

import pytest

from tests.conftest import MovableClock


@pytest.fixture
def clock() -> MovableClock:
    return MovableClock(now=datetime(2026, 6, 1, 9, 0, tzinfo=UTC))
