"""Zonal temperature: reading it and deriving the inputs the networks use.

The zonal temperatures come from acorn-julia, whose `climate_utils.tgw_to_zones` averages the TGW (IM3 Thermodynamic
Global Warming) 2 m air temperature over each NYISO load zone, weighting grid cells by their area inside the zone,
and whose 01_baseline notebook writes one file per TGW experiment, `zonal_T2C_<experiment>.csv` (columns: zone,
time in UTC, T2C in degrees C). This package reads those files; extracting them from TGW stays in acorn-julia.
"""
from pathlib import Path

import numpy as np
import pandas as pd

from .timefeatures import ZONES

PREVIOUS_HOURS = 24


def read_zonal_temperature(path, var: str = "T2C", zones=ZONES) -> pd.DataFrame:
    """Hourly temperature by zone as a wide frame: tz-naive UTC index, one column per zone in `zones` (by default
    NYISO's A-K).

    Reads acorn-julia's long format (columns `zone` or `ZONE`, `time`, and `var`) or a wide table (a `time` column or
    a time index, one column per zone), as .csv or .parquet."""
    path = Path(path)
    df = pd.read_parquet(path) if path.suffix == ".parquet" else pd.read_csv(path)
    cols = {c.lower(): c for c in df.columns}
    if "zone" in cols and var in df.columns:
        df = df.rename(columns={cols["zone"]: "zone", cols.get("time", "time"): "time"})
        wide = df.pivot_table(index="time", columns="zone", values=var, aggfunc="mean")
    else:
        if "time" in cols:
            df = df.set_index(cols["time"])
        elif not isinstance(df.index, pd.DatetimeIndex):
            df = df.set_index(df.columns[0])
        wide = df
    wide.index = pd.to_datetime(wide.index)
    if wide.index.tz is not None:
        wide.index = wide.index.tz_convert("UTC").tz_localize(None)
    wide.columns = [str(c) for c in wide.columns]
    missing = [z for z in zones if z not in wide.columns]
    if missing:
        raise ValueError(f"{path}: no temperature for zones {missing}")
    wide = wide[list(zones)].sort_index()
    wide.index.name = "time"
    return wide.astype(float)


def fill_gaps(temp: pd.DataFrame, max_interp_hours: int = 6) -> pd.DataFrame:
    """Fill missing hours: gaps of up to `max_interp_hours` by linear interpolation; longer ones from the other zones'
    mean plus this zone's mean offset from it in the same calendar month.

    Meant for station records, which have outages; gridded model output such as TGW has no gaps."""
    temp = temp.reindex(pd.date_range(temp.index.min(), temp.index.max(), freq="h"))
    temp = temp.interpolate(limit=max_interp_hours, limit_area="inside")
    for z in temp.columns:
        miss = temp[z].isna()
        if miss.any():
            others = temp.drop(columns=[z]).mean(axis=1)
            offset = (temp[z] - others).groupby(temp.index.month).mean()
            temp.loc[miss, z] = others[miss] + temp.index[miss].month.map(offset).to_numpy()
    return temp


def previous_mean(temp: pd.DataFrame, hours: int = PREVIOUS_HOURS) -> pd.DataFrame:
    """Mean of the previous `hours` hours (not including the current one), column by column.

    The first hour of a record has no previous hours and takes its own value; the next ones average what there is."""
    prev = temp.rolling(hours, min_periods=1).mean().shift(1)
    return prev.fillna(temp)


def temperature_inputs(temp: pd.DataFrame, zones=ZONES) -> pd.DataFrame:
    """T2C_<zone> and T24_<zone> (previous-24-hour mean) for each zone."""
    prev = previous_mean(temp[list(zones)])
    return pd.concat([temp[list(zones)].add_prefix("T2C_"), prev.add_prefix("T24_")], axis=1)


def weighted(temp: pd.DataFrame, weights: pd.Series) -> pd.Series:
    """Weighted mean over zones (weights normalized to sum to 1)."""
    w = weights.reindex(temp.columns).fillna(0.0)
    if w.sum() <= 0:
        raise ValueError("weights sum to zero")
    return pd.Series(temp.to_numpy() @ (w / w.sum()).to_numpy(), index=temp.index)


def has_full_year(temp: pd.DataFrame, year: int) -> bool:
    t = temp.index
    n = int(((t.year == year) & ~((t.month == 2) & (t.day == 29))).sum())
    return n == 8760 and not np.isnan(temp[t.year == year].to_numpy()).any()
