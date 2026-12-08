"""Time conventions and calendar inputs.

Times inside the package are tz-naive timestamps in UTC, one per hour. sienna_ny's series hold one year of 8,760 UTC
hours, starting at 00:00 UTC on 1 January, with 29 February removed, relabeled onto the 2019 calendar
(sienna_ny's preprocessing/ratings.py, `to_sienna_index`).

Day of week and holidays are taken in New York time, since load follows local schedules; hour and day of year stay
in UTC, as in acorn-julia's load model.
"""
import numpy as np
import pandas as pd
from pandas.tseries.holiday import USFederalHolidayCalendar

ZONES = list("ABCDEFGHIJK")
NY_TZ = "America/New_York"
SIENNA_YEAR = 2019
DOW_COLUMNS = [f"dow_{k}" for k in range(7)]          # Monday = 0, New York time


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


def calendar_features(times: pd.DatetimeIndex) -> pd.DataFrame:
    """hour and day_of_year (UTC), New York day of week one-hot (dow_0 = Monday) and a US federal holiday flag."""
    times = pd.DatetimeIndex(times)
    local = times.tz_localize("UTC").tz_convert(NY_TZ)
    ldate = local.normalize().tz_localize(None)
    hol = USFederalHolidayCalendar().holidays(ldate.min(), ldate.max())
    out = pd.DataFrame(index=times)
    out["hour"] = times.hour
    out["day_of_year"] = times.day_of_year
    dow = np.asarray(local.day_of_week)
    for k in range(7):
        out[f"dow_{k}"] = (dow == k).astype(float)
    out["holiday"] = ldate.isin(hol).astype(float)
    return out
