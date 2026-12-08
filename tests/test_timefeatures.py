import numpy as np
import pandas as pd
import pytest

from ny_load_model.timefeatures import (DOW_COLUMNS, calendar_features, same_position, standard_hours,
                                        to_sienna_index)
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


def test_previous_24_hour_mean():
    idx = pd.date_range("2000-01-01", periods=48, freq="h")
    temp = pd.DataFrame({"A": np.arange(48.0)}, index=idx)
    prev = previous_mean(temp)["A"]
    assert prev.iloc[0] == 0.0                       # no previous hours: its own value
    assert prev.iloc[1] == 0.0                       # mean of hour 0
    assert prev.iloc[24] == np.mean(np.arange(24))   # hours 0-23
    assert prev.iloc[47] == np.mean(np.arange(23, 47))
