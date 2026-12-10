"""Time conventions and calendar inputs.

Times inside the package are tz-naive timestamps in UTC, one per hour. sienna_ny's series hold one year of 8,760 UTC
hours, starting at 00:00 UTC on 1 January, with 29 February removed, relabeled onto the 2019 calendar
(sienna_ny's preprocessing/ratings.py, `to_sienna_index`).

Day of week and holidays are taken in the region's local time (New York's by default), since load follows local
schedules; hour and day of year stay in UTC, as in acorn-julia's load model. The holiday flag uses the US federal
calendar for New York and the US neighbors, and Ontario's public holidays for IESO.
"""
import numpy as np
import pandas as pd
from dateutil.relativedelta import MO
from pandas.tseries.holiday import (AbstractHolidayCalendar, GoodFriday, Holiday, USFederalHolidayCalendar,
                                    USLaborDay, next_monday, next_monday_or_tuesday)
from pandas.tseries.offsets import DateOffset

ZONES = list("ABCDEFGHIJK")
NY_TZ = "America/New_York"
SIENNA_YEAR = 2019
DOW_COLUMNS = [f"dow_{k}" for k in range(7)]          # Monday = 0, local time


def _victoria_day(dt):
    """The Monday before 25 May."""
    return dt - pd.Timedelta(days=dt.weekday() or 7)


class OntarioHolidayCalendar(AbstractHolidayCalendar):
    """Ontario's public holidays, and the Civic Holiday (first Monday in August), which is not a statutory holiday:
    Ontario Demand on it averaged 8% below the other Mondays from 20 July to 20 August in 2003-2019, and was lower in
    14 of the 17 years.

    A holiday that falls on a weekend is flagged on the following Monday, the day it is observed; when Christmas is
    observed on a Monday, Boxing Day is flagged on the Tuesday. Family Day starts in 2008."""
    rules = [
        Holiday("New Year's Day", month=1, day=1, observance=next_monday),
        Holiday("Family Day", month=2, day=1, offset=DateOffset(weekday=MO(3)), start_date="2008-01-01"),
        GoodFriday,
        Holiday("Victoria Day", month=5, day=25, observance=_victoria_day),
        Holiday("Canada Day", month=7, day=1, observance=next_monday),
        Holiday("Civic Holiday", month=8, day=1, offset=DateOffset(weekday=MO(1))),
        USLaborDay,
        Holiday("Thanksgiving", month=10, day=1, offset=DateOffset(weekday=MO(2))),
        Holiday("Christmas Day", month=12, day=25, observance=next_monday),
        Holiday("Boxing Day", month=12, day=26, observance=next_monday_or_tuesday),
    ]


HOLIDAY_CALENDARS = {"US": USFederalHolidayCalendar, "ON": OntarioHolidayCalendar}


def holiday_dates(holidays: str, start, end) -> pd.DatetimeIndex:
    """Dates flagged as holidays between `start` and `end` (inclusive), for a calendar in HOLIDAY_CALENDARS."""
    if holidays not in HOLIDAY_CALENDARS:
        raise ValueError(f"unknown holiday calendar {holidays!r}; known: {sorted(HOLIDAY_CALENDARS)}")
    return HOLIDAY_CALENDARS[holidays]().holidays(start, end)


def standard_hours(year: int) -> pd.DatetimeIndex:
    """The 8,760 UTC hours of `year` with 29 February removed."""
    t = pd.date_range(f"{year}-01-01", f"{year}-12-31 23:00", freq="h")
    return t[~((t.month == 2) & (t.day == 29))]


def to_sienna_index(df: pd.DataFrame) -> pd.DataFrame:
    """Relabel one standard year (8,760 UTC hours) onto sienna_ny's 2019 calendar."""
    if len(df) != 8760:
        raise ValueError(f"expected 8760 hourly rows, got {len(df)}")
    out = df.copy()
    out.index = standard_hours(SIENNA_YEAR)
    out.index.name = "datetime"
    return out


def same_position(times: pd.DatetimeIndex, calendar_year: int) -> pd.DatetimeIndex:
    """Map the hours of one standard year onto the same positions in `calendar_year`'s standard year.

    Used to give a weather year the day-of-week and holiday calendar of another year (by default sienna_ny's 2019),
    so that weekdays line up with the timestamps sienna_ny assigns."""
    times = pd.DatetimeIndex(times)
    year = times[0].year
    pos = standard_hours(year).get_indexer(times)
    if (pos < 0).any():
        raise ValueError(f"times are not all in the standard hours of {year} (29 February or another year?)")
    return standard_hours(calendar_year)[pos]


def calendar_features(times: pd.DatetimeIndex, timezone: str = NY_TZ, holidays: str = "US") -> pd.DataFrame:
    """hour and day_of_year (UTC), day of week one-hot (dow_0 = Monday) and a holiday flag, both in `timezone`.

    holidays: a key of HOLIDAY_CALENDARS ("US", the federal calendar, or "ON", Ontario's)."""
    times = pd.DatetimeIndex(times)
    local = times.tz_localize("UTC").tz_convert(timezone)
    ldate = local.normalize().tz_localize(None)
    hol = holiday_dates(holidays, ldate.min(), ldate.max())
    out = pd.DataFrame(index=times)
    out["hour"] = times.hour
    out["day_of_year"] = times.day_of_year
    dow = np.asarray(local.day_of_week)
    for k in range(7):
        out[f"dow_{k}"] = (dow == k).astype(float)
    out["holiday"] = ldate.isin(hol).astype(float)
    return out
