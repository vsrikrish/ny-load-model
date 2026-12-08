"""The electrification level: how much of the full-adoption building load a scenario takes, by sector and zone.

A level of 1 means every building in the NYISO region has the upgrade package. The level for a model year is set
by the scenario: a faster pace of electrification is a higher level reached by that year. Levels can be one number
per sector or one per zone, and calibrate() derives them from target annual increments (for example the EFS
electrification scenarios behind a GenX case, which use 2012 weather, so calibrate in the 2012 weather year).
"""
import pandas as pd

from .timefeatures import ZONES


def statewide(level: float, zones=ZONES) -> pd.Series:
    """The same level in every zone."""
    return pd.Series(float(level), index=list(zones), name="level")


def calibrate(full_adoption: pd.DataFrame, target_twh) -> pd.Series:
    """Levels that make the annual increment equal the target.

    full_adoption: hourly load at full adoption (MW) by zone, for one year of the calibration weather.
    target_twh: a number (statewide TWh: one level for every zone) or a Series of TWh by zone (one level per
    zone; zones not given keep level 0)."""
    energy = full_adoption.sum() / 1e6                       # MWh -> TWh
    if isinstance(target_twh, (int, float)):
        total = energy.sum()
        if total <= 0:
            raise ValueError("full-adoption energy is not positive")
        return statewide(target_twh / total, full_adoption.columns)
    target = pd.Series(target_twh, dtype=float).reindex(full_adoption.columns).fillna(0.0)
    bad = target[(target > 0) & (energy <= 0)]
    if len(bad):
        raise ValueError(f"zones {list(bad.index)} have a target but no full-adoption energy")
    return (target / energy.where(energy > 0)).fillna(0.0).rename("level")


def apply(full_adoption: pd.DataFrame, levels: pd.Series) -> pd.DataFrame:
    """Hourly load (MW) at the given levels."""
    return full_adoption * levels.reindex(full_adoption.columns).fillna(0.0)
