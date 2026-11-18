"""Learner days in Kazakhstan time (single zone, UTC+5 since 1 March 2024)."""

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

KZ = ZoneInfo("Asia/Almaty")
WEEK_DAYS = 7


def local_day(moment: datetime) -> date:
    return moment.astimezone(KZ).date()


@dataclass(frozen=True)
class Streak:
    days: int
    today_done: bool
    best: int


@dataclass(frozen=True)
class DayCount:
    date: date
    missions: int


def _run_ending(days: set[date], last: date) -> int:
    length = 0
    while last - timedelta(days=length) in days:
        length += 1
    return length


def streaks(days: set[date], today: date) -> Streak:
    """The streak ends today, or yesterday if today has nothing yet: it lasts until the day is over."""
    today_done = today in days
    current = _run_ending(days, today if today_done else today - timedelta(days=1))
    best = max((_run_ending(days, d) for d in days if d + timedelta(days=1) not in days), default=0)
    return Streak(days=current, today_done=today_done, best=best)


def week(counts: dict[date, int], today: date) -> list[DayCount]:
    start = today - timedelta(days=WEEK_DAYS - 1)
    return [
        DayCount(start + timedelta(days=i), counts.get(start + timedelta(days=i), 0))
        for i in range(WEEK_DAYS)
    ]
