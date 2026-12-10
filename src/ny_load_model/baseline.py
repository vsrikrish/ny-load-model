"""Baseline load: electricity use by zone as a function of weather and calendar, before the added electrification
that the building networks model.

One network predicts all of a region's zones at once (NYISO's 11 by default) from:
- hour and day of year (UTC);
- each zone's temperature and its mean over the previous 24 hours;
- day of week in the region's local time (one-hot) and a holiday flag (New York time and the US federal calendar by
  default; see timefeatures);
- calendar year, which absorbs trends in load over the training years.

It uses no lagged load, so a weather year is predicted hour by hour with no recursion. (acorn-julia's network takes
the previous two days' mean load as inputs and feeds its own predictions back in simulation; in a 2016 test that
recursion lost the weekly cycle and, in two of six networks with day of week, grew without bound.)

In simulation the year input is fixed (by default at the last training year), so every weather year is predicted at
that year's load level.
"""
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from . import networks
from .timefeatures import DOW_COLUMNS, NY_TZ, ZONES, calendar_features, same_position
from .weather import temperature_inputs


def feature_names(zones=ZONES) -> list[str]:
    return (["hour", "day_of_year"] + [f"T2C_{z}" for z in zones] + [f"T24_{z}" for z in zones]
            + DOW_COLUMNS + ["holiday", "year"])


def build_features(temp: pd.DataFrame, times=None, year="actual", calendar_year=None, zones=ZONES,
                   timezone: str = NY_TZ, holidays: str = "US") -> pd.DataFrame:
    """Inputs for the hours `times` (default: every hour of `temp`).

    temp: hourly zonal temperature (UTC). Pass the whole record, not only `times`, so that the first hours of a
    year get the previous day's temperatures.
    year: "actual" uses each hour's own year; a number fixes it.
    calendar_year: if given, day of week, holidays, hour and day of year are taken from the same position in this
    year (see timefeatures.same_position); `times` must then be one standard year.
    timezone, holidays: the time zone in which day of week and holidays are taken, and the holiday calendar."""
    tin = temperature_inputs(temp, zones)
    times = tin.index if times is None else pd.DatetimeIndex(times)
    X = tin.reindex(times)
    cal_times = times if calendar_year is None else same_position(times, calendar_year)
    cal = calendar_features(cal_times, timezone, holidays)
    cal.index = times
    X = pd.concat([cal, X], axis=1)
    X["year"] = times.year if year == "actual" else float(year)
    return X


@dataclass
class BaselineModel:
    zones: list[str] = field(default_factory=lambda: list(ZONES))
    ensemble: networks.Ensemble = None
    train_years: list[int] = field(default_factory=list)
    timezone: str = NY_TZ
    holidays: str = "US"

    @property
    def default_year(self) -> int:
        return max(self.train_years)

    @classmethod
    def fit(cls, load: pd.DataFrame, temp: pd.DataFrame, years=None, seeds=networks.SEEDS, verbose=True,
            zones=None, timezone: str = NY_TZ, holidays: str = "US"):
        """Train on the hours where both load and temperature exist (and, if given, whose year is in `years`).

        load and temp: wide hourly frames in UTC with one column per zone (by default NYISO's A-K).
        zones: the zones to model, each a column of both frames; timezone, holidays: see build_features."""
        self = cls(zones=list(ZONES if zones is None else zones), timezone=timezone, holidays=holidays)
        X = build_features(temp, zones=self.zones, timezone=self.timezone, holidays=self.holidays)
        data = X.join(load[self.zones], how="inner")
        if years is not None:
            data = data[data.index.year.isin(list(years))]
        data = data.dropna()
        if data.empty:
            raise ValueError("no hours with both load and temperature")
        self.train_years = sorted(int(y) for y in np.unique(data.index.year))
        if verbose:
            print(f"baseline: {len(data):,} hours, {self.train_years[0]}-{self.train_years[-1]}", flush=True)
        self.ensemble = networks.Ensemble(feature_names(self.zones), list(self.zones))
        self.ensemble.fit(data, data, seeds=seeds, verbose=verbose)
        return self

    def predict(self, temp: pd.DataFrame, times=None, year=None, calendar_year=None) -> pd.DataFrame:
        """Hourly load (MW) by zone for `times` (default: every hour of `temp`).

        year: None fixes the year input at the last training year; "actual" uses each hour's own year (for testing
        against observed load); a number fixes it at that year."""
        y = self.default_year if year is None else year
        # models saved before the time zone and holiday calendar became fields are New York models
        X = build_features(temp, times, year=y, calendar_year=calendar_year, zones=self.zones,
                           timezone=getattr(self, "timezone", NY_TZ), holidays=getattr(self, "holidays", "US"))
        if X.isna().any().any():
            raise ValueError("missing temperature for some of the requested hours")
        return self.ensemble.predict(X)

    def save(self, path):
        networks.save(self, path, dict(kind="baseline", zones=self.zones, features=self.ensemble.features,
                                       train_years=self.train_years, seeds=len(self.ensemble.models),
                                       default_year=self.default_year, timezone=self.timezone,
                                       holidays=self.holidays))

    @staticmethod
    def load(path) -> "BaselineModel":
        return networks.load(path)
