"""Shared US market calendar (NYSE), Dec 19, 2026: one place for full closes and 1:00 PM ET early closes.

Used by market_dash_fetch.py (same MARKET_HOLIDAYS / MARKET_EARLY_CLOSE names as before), outlook_build.py,
archive_daily.py, and at the repo root gex_history.py, qqq_greeks_logger_alpaca.py and qqq_candle_history.py
(they add market-dash/ to the end of sys.path). Add next year's dates here, nowhere else.
Standard library only, no side effects on import.
"""
import datetime as dt
from zoneinfo import ZoneInfo

NY = ZoneInfo("America/New_York")

# NYSE full closes (moved here from market_dash_fetch.py, Nov 29 list, unchanged).
MARKET_HOLIDAYS = {
    "2026-01-01", "2026-01-19", "2026-02-16", "2026-04-03", "2026-05-25", "2026-06-19", "2026-07-03",
    "2026-09-07", "2026-11-26", "2026-12-25",
    "2027-01-01", "2027-01-18", "2027-02-15", "2027-03-26", "2027-05-31", "2027-06-18", "2027-07-05",
    "2027-09-06", "2027-11-25", "2027-12-24",
}

# 1:00 PM ET (10:00 AM PT) early closes: day after Thanksgiving, Christmas Eve (moved from market_dash_fetch.py).
# Dec 19 check: 2027-12-23 removed. NYSE's 2026-2028 calendar lists only Nov 26 as a 2027 early close
# (Christmas 2027 is observed Fri Dec 24, a full close; Thu Dec 23 is a normal 4 PM day, as in 2021).
MARKET_EARLY_CLOSE = {"2026-11-27", "2026-12-24", "2027-11-26"}

OPEN_MIN_ET = 9 * 60 + 30
CLOSE_MIN_ET = 16 * 60
EARLY_CLOSE_MIN_ET = 13 * 60


def _iso(day):
    return day.isoformat() if isinstance(day, (dt.date, dt.datetime)) else str(day)[:10]


def is_session(day):
    """True on a weekday that is not an NYSE full close (early-close days ARE sessions)."""
    s = _iso(day)
    try:
        d = dt.date.fromisoformat(s)
    except ValueError:
        return False
    return d.weekday() < 5 and s not in MARKET_HOLIDAYS


def is_early_close(day):
    return _iso(day) in MARKET_EARLY_CLOSE


def close_min_et(day):
    """The regular session's end as minutes after midnight ET (minute starts run OPEN_MIN_ET .. close-1)."""
    return EARLY_CLOSE_MIN_ET if is_early_close(day) else CLOSE_MIN_ET


def close_dt(day):
    """The session's close as an aware datetime (America/New_York)."""
    d = dt.date.fromisoformat(_iso(day))
    m = close_min_et(d)
    return dt.datetime(d.year, d.month, d.day, m // 60, m % 60, tzinfo=NY)


def next_session(day):
    d = dt.date.fromisoformat(_iso(day)) + dt.timedelta(days=1)
    while not is_session(d):
        d += dt.timedelta(days=1)
    return d.isoformat()


def today_ny(now=None):
    now = now or dt.datetime.now(dt.timezone.utc)
    return now.astimezone(NY).date().isoformat()
