"""Historical NYISO zonal load: download and preparation.

The source is NYISO's integrated real-time actual load (palIntegrated), one zip per month of daily CSV files, at
https://mis.nyiso.com/public/csv/palIntegrated/<YYYYMM01>palIntegrated_csv.zip. Each row is one zone and one hour,
stamped in local time with a "Time Zone" column (EST or EDT), which this module uses to convert to UTC. In 2004 and
2005 New York City and Long Island are reported as one zone, N.Y.C._LONGIL, split here 2.5:1 into J and K as
acorn-julia's 01_nyiso_load.py does.
"""
import io
import urllib.request
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd

from .timefeatures import ZONES

URL = "https://mis.nyiso.com/public/csv/palIntegrated/{stamp}palIntegrated_csv.zip"
NAMES = {"WEST": "A", "GENESE": "B", "CENTRL": "C", "NORTH": "D", "MHK VL": "E", "CAPITL": "F", "HUD VL": "G",
         "MILLWD": "H", "DUNWOD": "I", "N.Y.C.": "J", "LONGIL": "K"}
COMBINED = "N.Y.C._LONGIL"
SPLIT = {"J": 2.5 / 3.5, "K": 1.0 / 3.5}


def month_stamps(first_year: int, last_year: int) -> list[str]:
    return [f"{y}{m:02d}01" for y in range(first_year, last_year + 1) for m in range(1, 13)]


def download(first_year: int, last_year: int, zip_dir, verbose=True) -> list[Path]:
    """Download the monthly zips to zip_dir (each already there is kept)."""
    d = Path(zip_dir)
    d.mkdir(parents=True, exist_ok=True)
    paths = []
    for stamp in month_stamps(first_year, last_year):
        p = d / f"{stamp}palIntegrated_csv.zip"
        if not p.exists():
            if verbose:
                print(f"downloading {p.name}", flush=True)
            part = p.with_suffix(".part")
            urllib.request.urlretrieve(URL.format(stamp=stamp), part)
            zipfile.ZipFile(part).testzip()
            part.rename(p)
        paths.append(p)
    return paths


def read_month(path) -> pd.DataFrame:
    frames = []
    with zipfile.ZipFile(path) as z:
        for name in sorted(z.namelist()):
            frames.append(pd.read_csv(io.BytesIO(z.read(name))))
    return pd.concat(frames, ignore_index=True)


def prepare(zip_dir, first_year: int, last_year: int, max_interp_hours: int = 3) -> pd.DataFrame:
    """Hourly load (MW) by zone in UTC: tz-naive index, columns A-K. Up to `max_interp_hours` hours of each gap are
    filled by linear interpolation (the first ones, if the gap is longer); the rest stay missing."""
    d = pd.concat([read_month(Path(zip_dir) / f"{s}palIntegrated_csv.zip")
                   for s in month_stamps(first_year, last_year)], ignore_index=True)
    local = pd.to_datetime(d["Time Stamp"], format="%m/%d/%Y %H:%M:%S")
    offset = np.where(d["Time Zone"].str.strip() == "EDT", 4, 5)
    d["utc"] = local + pd.to_timedelta(offset, unit="h")
    parts = [d[d["Name"].isin(NAMES)].assign(zone=lambda x: x["Name"].map(NAMES))]
    comb = d[d["Name"] == COMBINED]
    for z, f in SPLIT.items():
        parts.append(comb.assign(zone=z, **{"Integrated Load": comb["Integrated Load"] * f}))
    d = pd.concat(parts)
    load = d.pivot_table(index="utc", columns="zone", values="Integrated Load", aggfunc="mean")[ZONES]
    load = load.reindex(pd.date_range(load.index.min(), load.index.max(), freq="h"))
    load = load.interpolate(limit=max_interp_hours, limit_area="inside")
    load.index.name = "time"
    return load
