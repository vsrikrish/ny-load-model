"""Hourly 2 m air temperature at chosen TGW grid cells, for one TGW experiment.

Usage, from the repository root on Hopper, in an environment installed with `uv sync --extra parquet --extra tgw`:
    .venv/bin/python scripts/hopper/extract_tgw_cells.py <TGW directory> <experiment> <cities CSV> <out .parquet> \\
        [--max-files N]
extract_tgw_cells.sbatch runs it for all nine experiments.

<TGW directory> holds one folder per experiment (e.g. historical_1980_2019, rcp85hotter_2060_2099), each with weekly
files hourly/tgw_wrf_<scenario>_hourly_<start>.nc. <cities CSV> is src/ny_load_model/data/neighbor_cities.csv (or
any table with columns x and y holding 1-based west_east and south_north indices); every distinct (x, y) in it is
extracted. --max-files reads only the first N files, for a quick test.

Writes one float32 column per cell, named x<x>_y<y>, in degrees C, indexed by the hours in WRF's Times (UTC,
tz-naive). TGW's weekly files do not overlap (each runs from 01:00 on its start date to 00:00 on the next file's), but
if an hour appears in two files, the value from the file whose name sorts first is kept. The run stops if T2's units
attribute is missing or not K, or if any extracted value is missing (masked or NaN), and prints the number of gaps in
the hourly index and the first ten.
"""
import argparse
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
from netCDF4 import Dataset, chartostring


def cell_table(cities_csv) -> pd.DataFrame:
    cells = pd.read_csv(cities_csv)[["x", "y"]].drop_duplicates().sort_values(["y", "x"]).reset_index(drop=True)
    cells["name"] = "x" + cells["x"].astype(str) + "_y" + cells["y"].astype(str)
    return cells


def read_file(path, xi, yi):
    """Times (UTC) and T2 (degrees C) at the cells with 0-based indices xi, yi, from one weekly file."""
    with Dataset(path) as nc:
        tv = nc["Times"]
        tv.set_auto_mask(False)
        times = pd.to_datetime(chartostring(tv[:]), format="%Y-%m-%d_%H:%M:%S")
        t2 = nc["T2"]
        units = getattr(t2, "units", None)
        if units != "K":
            raise ValueError(f"{path}: T2 units are {units!r}, expected 'K'")
        y0, y1, x0, x1 = yi.min(), yi.max() + 1, xi.min(), xi.max() + 1
        box = t2[:, y0:y1, x0:x1]           # masked where T2 holds its fill value
    values = np.ma.filled(np.ma.asarray(box[:, yi - y0, xi - x0], dtype=np.float32), np.nan) - np.float32(273.15)
    return times, values


def extract(files, cells: pd.DataFrame, log=print) -> pd.DataFrame:
    xi, yi = cells["x"].to_numpy() - 1, cells["y"].to_numpy() - 1
    times, values = [], []
    start = time.time()
    for k, f in enumerate(files):
        t, v = read_file(f, xi, yi)
        times.append(t)
        values.append(v)
        if k % 100 == 0 or k == len(files) - 1:
            log(f"  {k + 1}/{len(files)} {Path(f).name} ({time.time() - start:.0f} s)")
    df = pd.DataFrame(np.concatenate(values), index=pd.DatetimeIndex(np.concatenate(times), name="time"),
                      columns=cells["name"].to_list())
    df = df[~df.index.duplicated(keep="first")].sort_index()
    if df.isna().any().any():
        raise ValueError("missing values in T2")
    return df


def main(argv=None):
    a = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    a.add_argument("tgw_dir")
    a.add_argument("experiment")
    a.add_argument("cities_csv")
    a.add_argument("out")
    a.add_argument("--max-files", type=int)
    args = a.parse_args(argv)
    folder = Path(args.tgw_dir) / args.experiment / "hourly"
    files = sorted(folder.glob("tgw_wrf_*_hourly_*.nc"))
    if not files:
        raise SystemExit(f"no tgw_wrf_*_hourly_*.nc files in {folder}")
    files = files[:args.max_files] if args.max_files else files
    cells = cell_table(args.cities_csv)
    print(f"{args.experiment}: {len(files)} files, {len(cells)} cells", flush=True)
    df = extract(files, cells, log=lambda m: print(m, flush=True))
    steps = df.index.to_series().diff().dropna()
    gaps = steps[steps != pd.Timedelta("1h")]
    print(f"{len(df)} hours, {df.index.min()} to {df.index.max()} UTC; {len(gaps)} gaps in the hourly index")
    for t, step in gaps.head(10).items():
        print(f"  gap of {step} before {t}")
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(args.out, compression="zstd")
    print(f"wrote {args.out}")


if __name__ == "__main__":
    sys.exit(main())
