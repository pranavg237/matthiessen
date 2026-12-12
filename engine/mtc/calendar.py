"""NYSE trading days, from the exchange's holiday rules, for any year.

Enough for daily-bar checks such as "did yesterday's bars arrive?". Early closes count as
normal sessions for daily bars. One-off closures (national days of mourning and the like) are
not predictable: add them to EXTRA_CLOSURES when the exchange announces them.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta

EXTRA_CLOSURES = {
    date(2012, 10, 29), date(2012, 10, 30),     # Hurricane Sandy
    date(2018, 12, 5),                          # President G. H. W. Bush
    date(2025, 1, 9),                           # President Carter
}

SESSION_CLOSE = time(16, 0)


def _easter(y: int) -> date:
    """Gregorian Easter Sunday (anonymous Gregorian algorithm)."""
    a, b, c = y % 19, y // 100, y % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month = (h + l - 7 * m + 114) // 31
    day = (h + l - 7 * m + 114) % 31 + 1
    return date(y, month, day)


def _nth_weekday(y: int, month: int, weekday: int, n: int) -> date:
    """n-th (1-based) weekday (Mon=0) of a month; n = -1 for the last."""
    if n > 0:
        d = date(y, month, 1)
        d += timedelta(days=(weekday - d.weekday()) % 7)
        return d + timedelta(weeks=n - 1)
    d = date(y + (month == 12), month % 12 + 1, 1) - timedelta(days=1)
    return d - timedelta(days=(d.weekday() - weekday) % 7)


def _observed(d: date) -> date:
    """Saturday holidays move to Friday, Sunday ones to Monday."""
    if d.weekday() == 5:
        return d - timedelta(days=1)
    if d.weekday() == 6:
        return d + timedelta(days=1)
    return d


def holidays(y: int) -> set[date]:
    out = set()
    ny = date(y, 1, 1)
    if ny.weekday() == 6:
        out.add(ny + timedelta(days=1))
    elif ny.weekday() != 5:          # NYSE does not close the Friday before a Saturday New Year
        out.add(ny)
    out.add(_nth_weekday(y, 1, 0, 3))                    # Martin Luther King Jr. Day
    out.add(_nth_weekday(y, 2, 0, 3))                    # Washington's Birthday
    out.add(_easter(y) - timedelta(days=2))              # Good Friday
    out.add(_nth_weekday(y, 5, 0, -1))                   # Memorial Day
    if y >= 2022:
        out.add(_observed(date(y, 6, 19)))               # Juneteenth
    out.add(_observed(date(y, 7, 4)))                    # Independence Day
    out.add(_nth_weekday(y, 9, 0, 1))                    # Labor Day
    out.add(_nth_weekday(y, 11, 3, 4))                   # Thanksgiving
    out.add(_observed(date(y, 12, 25)))                  # Christmas
    return {d for d in out if d.year == y}


_cache: dict[int, set[date]] = {}


def is_session(d: date) -> bool:
    if d.weekday() >= 5 or d in EXTRA_CLOSURES:
        return False
    h = _cache.get(d.year)
    if h is None:
        h = _cache[d.year] = holidays(d.year)
    return d not in h


def previous_session(d: date) -> date:
    """The last session strictly before d."""
    d -= timedelta(days=1)
    while not is_session(d):
        d -= timedelta(days=1)
    return d


def next_session(d: date) -> date:
    """The first session strictly after d."""
    d += timedelta(days=1)
    while not is_session(d):
        d += timedelta(days=1)
    return d


def last_complete_session(now: datetime, settle: timedelta = timedelta(minutes=45)) -> date:
    """The most recent session whose daily bar should exist at `now` (engine time, US/Eastern):
    today once `settle` has passed after the close, otherwise the session before."""
    today = now.date()
    if is_session(today) and now >= datetime.combine(today, SESSION_CLOSE) + settle:
        return today
    return previous_session(today)
