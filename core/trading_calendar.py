import pandas as pd
import pandas_market_calendars as mcal
from functools import lru_cache
from datetime import date

# NSE calendar
_nse = mcal.get_calendar("NSE")

# Exchange-level overrides required for Indian ad-hoc holidays and special
# weekend sessions that are not consistently represented by the upstream
# calendar package.
_NSE_ADHOC_HOLIDAYS = {
    date(2024, 1, 22),
    date(2024, 5, 20),
    date(2024, 11, 20),
    date(2026, 1, 15),
}

_NSE_SPECIAL_TRADING_SESSIONS = {
    date(2020, 11, 14),
    date(2023, 11, 12),
    date(2024, 3, 2),
    date(2024, 5, 18),
    date(2025, 2, 1),
    date(2026, 2, 1),
}


@lru_cache(maxsize=32)
def _get_trading_days(start: str, end: str):
    start_date = pd.Timestamp(start).date()
    end_date = pd.Timestamp(end).date()
    schedule = _nse.schedule(start_date=start_date, end_date=end_date)
    days = set(schedule.index.date)
    days.update(
        special_day
        for special_day in _NSE_SPECIAL_TRADING_SESSIONS
        if start_date <= special_day <= end_date
    )
    days.difference_update(
        holiday
        for holiday in _NSE_ADHOC_HOLIDAYS
        if start_date <= holiday <= end_date
    )
    return tuple(sorted(days))


def get_trading_days_between(start: date, end: date) -> list[date]:
    """
    Returns all trading days between start and end dates, inclusive.
    """
    if end < start:
        return []
    return list(_get_trading_days(str(start), str(end)))


def get_next_trading_day(d: date) -> date:
    """
    Returns next trading day AFTER given date
    """
    days = _get_trading_days(str(d), str(d + pd.Timedelta(days=10)))
    for td in days:
        if td > d:
            return td
    raise ValueError("No next trading day found")


def add_trading_days(start_date: date, n: int) -> date:
    """
    Returns N-th trading day AFTER start_date
    """
    buffer_days = n * 3  # safe buffer for holidays
    days = _get_trading_days(
        str(start_date),
        str(start_date + pd.Timedelta(days=buffer_days))
    )

    days = [d for d in days if d > start_date]

    if len(days) < n:
        raise ValueError("Not enough trading days in range")

    return days[n - 1]
