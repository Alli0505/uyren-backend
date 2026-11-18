from datetime import UTC, date, datetime

import pytest

from app.modules.progress.days import KZ, local_day, streaks, week


def test_kazakhstan_is_utc_plus_five():
    assert datetime(2026, 11, 18, 12, tzinfo=UTC).astimezone(KZ).utcoffset().total_seconds() == 5 * 3600


def test_local_day_turns_at_19_utc():
    assert local_day(datetime(2026, 11, 18, 18, 59, tzinfo=UTC)) == date(2026, 11, 18)
    assert local_day(datetime(2026, 11, 18, 19, 0, tzinfo=UTC)) == date(2026, 11, 19)


TODAY = date(2026, 11, 18)


def d(day):
    return date(2026, 11, day)


@pytest.mark.parametrize(
    ("days", "expected"),
    [
        (set(), (0, False, 0)),
        ({d(18)}, (1, True, 1)),
        ({d(16), d(17), d(18)}, (3, True, 3)),
        ({d(16), d(17)}, (2, False, 2)),  # today not done yet: the streak is still alive
        ({d(15), d(16)}, (0, False, 2)),  # yesterday missed: broken
        ({d(1), d(2), d(3), d(4), d(5), d(17), d(18)}, (2, True, 5)),
    ],
)
def test_streaks(days, expected):
    current, today_done, best = expected

    result = streaks(days, TODAY)

    assert (result.days, result.today_done, result.best) == (current, today_done, best)


def test_week_is_seven_days_oldest_first_ending_today():
    counts = {d(12): 1, d(18): 3, d(10): 9}

    strip = week(counts, TODAY)

    assert [s.date for s in strip] == [d(i) for i in range(12, 19)]
    assert [s.missions for s in strip] == [1, 0, 0, 0, 0, 0, 3]
