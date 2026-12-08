"""Smoke test: train the baseline on one airport per zone (NOAA ISD), 2004-2019 without the test year, and score it.

Usage: python -I scripts/smoke_baseline.py <dir with load.parquet and temp.parquet> [test year, default 2016]

The inputs are wide hourly UTC tables (zones A-K) from the day-of-week experiment of 2026-12-08. The test year is
scored with its own year as the year input (it lies between training years).
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from ny_load_model.baseline import BaselineModel
from ny_load_model.timefeatures import ZONES
from ny_load_model.weather import fill_gaps

data = Path(sys.argv[1])
test = int(sys.argv[2]) if len(sys.argv) > 2 else 2016
load = pd.read_parquet(data / "load.parquet")
temp = fill_gaps(pd.read_parquet(data / "temp.parquet"))
years = [y for y in sorted(set(load.index.year)) if y != test]
m = BaselineModel.fit(load, temp, years=years)
obs = load[load.index.year == test].dropna()
pred = m.predict(temp, obs.index, year="actual")
for name, y, f in [("NYCA", obs[ZONES].sum(axis=1), pred.sum(axis=1))] + [(z, obs[z], pred[z]) for z in ZONES]:
    e = f - y
    print(f"{name:5s} MAPE {100 * (e.abs() / y).mean():5.2f}%  RMSE {np.sqrt((e ** 2).mean()):7.1f} MW  "
          f"bias {100 * e.mean() / y.mean():+.2f}%")
