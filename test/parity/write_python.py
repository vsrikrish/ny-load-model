"""Synthetic inputs and the Python package's outputs on them, for the Julia port's parity check (compare.jl).

Usage, from the repository root: uv run python test/parity/write_python.py <output directory>
Then: julia --project=. test/parity/compare.jl <output directory>
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from ny_load_model.timefeatures import calendar_features, holiday_dates
from ny_load_model import weather

out = Path(sys.argv[1])
out.mkdir(parents=True, exist_ok=True)
t = pd.date_range("1980-01-01 00:00", "2100-12-31 23:00", freq="h")
for tz, cal in [("America/New_York", "US"), ("America/Toronto", "ON"), ("America/Chicago", "US")]:
    f = calendar_features(t, timezone=tz, holidays=cal)
    f.index.name = "time"
    f.reset_index().to_parquet(out / f"calendar_{cal}_{tz.split('/')[1]}.parquet")
for cal in ["US", "ON"]:
    pd.Series(holiday_dates(cal, "1950-01-01", "2150-12-31")).dt.strftime("%Y-%m-%d").to_csv(
        out / f"holidays_{cal}.csv", index=False, header=["date"])

rng = np.random.default_rng(7)
idx = pd.date_range("2000-01-01", periods=24 * 400, freq="h")
temp = pd.DataFrame(rng.normal(10, 8, (len(idx), 11)), index=idx, columns=list("ABCDEFGHIJK"))
for z, (s, n) in zip("ABCDE", [(100, 3), (500, 6), (900, 7), (2000, 40), (5000, 200)]):
    temp.iloc[s:s + n, temp.columns.get_loc(z)] = np.nan          # gaps of 3, 6, 7, 40, 200 hours
temp.iloc[3000:3010, :3] = np.nan                                  # the same hours missing in three zones
temp = temp.drop(idx[7000:7005])                                   # hours missing from the index
temp.index.name = "time"
temp.reset_index().to_parquet(out / "temp_in.parquet")
filled = weather.fill_gaps(temp)
filled.index.name = "time"
filled.reset_index().to_parquet(out / "fill_gaps.parquet")
ti = weather.temperature_inputs(filled)
ti.index.name = "time"
ti.reset_index().to_parquet(out / "temperature_inputs.parquet")
pm = weather.previous_mean(temp)                                   # with gaps
pm.index.name = "time"
pm.reset_index().to_parquet(out / "previous_mean_gaps.parquet")

w = weather.read_neighbor_weights()
cells = sorted(set("x" + w["x"].astype(str) + "_y" + w["y"].astype(str)))
cidx = pd.date_range("2010-01-01", periods=500, freq="h")
cell_t = pd.DataFrame(rng.normal(5, 10, (len(cidx), len(cells))), index=cidx, columns=cells)
cell_t.index.name = "time"
cell_t.reset_index().to_parquet(out / "cells_in.parquet")
zones = weather.zone_temperature(cell_t, w)
zones.index.name = "time"
zones.reset_index().to_parquet(out / "zone_temperature.parquet")
reg = pd.concat({g: weather.region_temperature(zones, g) for g in ["NENG_Rest", "PJM_East", "PJM_Rest", "IESO", "PJM"]},
                axis=1)
reg.index.name = "time"
reg.reset_index().to_parquet(out / "region_temperature.parquet")
print("wrote", sorted(p.name for p in out.iterdir()))
