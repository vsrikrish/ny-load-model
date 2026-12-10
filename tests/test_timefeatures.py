import numpy as np
import pandas as pd
import pytest

from ny_load_model.timefeatures import (DOW_COLUMNS, calendar_features, holiday_dates, same_position,
                                        standard_hours, to_sienna_index)
from ny_load_model.weather import previous_mean


def test_standard_hours_drop_feb29():
    t = standard_hours(2016)
    assert len(t) == 8760
    assert not ((t.month == 2) & (t.day == 29)).any()
    assert t[0] == pd.Timestamp("2016-01-01 00:00") and t[-1] == pd.Timestamp("2016-12-31 23:00")


def test_to_sienna_index():
    df = pd.DataFrame({"A": np.arange(8760.0)}, index=standard_hours(1983))
    out = to_sienna_index(df)
    assert out.index[0] == pd.Timestamp("2019-01-01 00:00") and out.index[-1] == pd.Timestamp("2019-12-31 23:00")
    assert out.index.name == "datetime" and (out["A"].to_numpy() == df["A"].to_numpy()).all()
    with pytest.raises(ValueError):
        to_sienna_index(df.iloc[:-1])


def test_day_of_week_is_new_york_time_across_dst():
    # 2016-07-04 03:00 UTC is 23:00 EDT on Sunday 3 July; 2016-01-04 04:00 UTC is 23:00 EST on Sunday 3 January
    t = pd.DatetimeIndex(["2016-07-04 03:00", "2016-07-04 04:00", "2016-01-04 04:00", "2016-01-04 05:00"])
    f = calendar_features(t)
    dow = f[DOW_COLUMNS].to_numpy().argmax(axis=1)
    assert list(dow) == [6, 0, 6, 0]                 # Sunday, Monday, Sunday, Monday
    assert (f[DOW_COLUMNS].sum(axis=1) == 1).all()
    assert list(f["hour"]) == [3, 4, 4, 5]           # hour stays UTC


def test_holidays_in_new_york_time():
    # Independence Day 2016 (Monday): 04:00 UTC on 4 July is 00:00 EDT, a holiday; 03:00 UTC is still 3 July
    f = calendar_features(pd.DatetimeIndex(["2016-07-04 03:00", "2016-07-04 04:00", "2016-12-26 12:00"]))
    assert list(f["holiday"]) == [0.0, 1.0, 1.0]     # Christmas 2016 observed on Monday 26 December


def test_same_position_maps_onto_calendar_year():
    t = standard_hours(1983)
    m = same_position(t, 2019)
    assert m[0] == pd.Timestamp("2019-01-01 00:00") and len(m) == 8760
    leap = standard_hours(2016)
    m = same_position(leap, 2019)
    assert m[24 * 59] == pd.Timestamp("2019-03-01 00:00")    # 1 March 2016 follows 28 February
    with pytest.raises(ValueError):
        same_position(pd.DatetimeIndex(["2016-02-29 00:00"]), 2019)


def test_ontario_holidays():
    on = holiday_dates("ON", "2018-01-01", "2021-12-31").strftime("%Y-%m-%d").to_list()
    expected = [
        "2019-02-18",                    # Family Day, third Monday of February
        "2019-04-19",                    # Good Friday
        "2019-05-20",                    # Victoria Day, the Monday before 25 May
        "2018-07-02",                    # Canada Day 2018 (a Sunday) observed on Monday
        "2019-08-05",                    # Civic Holiday, first Monday of August
        "2019-09-02",                    # Labour Day
        "2019-10-14",                    # Thanksgiving, second Monday of October
        "2021-12-27", "2021-12-28",      # Christmas (Saturday) and Boxing Day (Sunday) 2021, observed Mon and Tue
    ]
    assert set(expected) <= set(on)
    assert "2019-07-04" not in on and "2019-11-28" not in on        # US holidays are not Ontario's
    assert "2007-02-19" not in holiday_dates("ON", "2007-01-01", "2007-12-31").strftime("%Y-%m-%d")  # no Family Day


def test_calendar_features_time_zone_and_calendar():
    # 05:30 UTC on Monday 18 February 2019 is 00:30 EST (Family Day in Ontario) and 23:30 CST on Sunday 17 February
    t = pd.DatetimeIndex(["2019-02-18 05:30"])
    on = calendar_features(t, holidays="ON")
    chicago = calendar_features(t, timezone="America/Chicago")
    assert on["holiday"].iloc[0] == 1.0 and on[DOW_COLUMNS].to_numpy().argmax() == 0
    assert chicago[DOW_COLUMNS].to_numpy().argmax() == 6
    assert calendar_features(t)["holiday"].iloc[0] == 1.0          # also Presidents' Day in the US calendar
    with pytest.raises(ValueError, match="unknown holiday calendar"):
        calendar_features(t, holidays="QC")


def test_previous_24_hour_mean():
    idx = pd.date_range("2000-01-01", periods=48, freq="h")
    temp = pd.DataFrame({"A": np.arange(48.0)}, index=idx)
    prev = previous_mean(temp)["A"]
    assert prev.iloc[0] == 0.0                       # no previous hours: its own value
    assert prev.iloc[1] == 0.0                       # mean of hour 0
    assert prev.iloc[24] == np.mean(np.arange(24))   # hours 0-23
    assert prev.iloc[47] == np.mean(np.arange(23, 47))
