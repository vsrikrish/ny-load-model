"""Hourly NYISO zonal load (palIntegrated) and station temperature per zone, in UTC, for the day-of-week experiment.

Usage: python -I dow_prep.py <nyiso zips dir> <isd-lite dir> <out dir> <first year> <last year>

Load: NYISO's integrated real-time actual load, local time (EST/EDT) converted to UTC; the combined N.Y.C._LONGIL zone
of 2004-2005 is split 2.5:1 into J and K, as acorn-julia's 01_nyiso_load.py does. Temperature: NOAA ISD-Lite hourly
air temperature (UTC) at one airport per zone, gaps of up to 6 h interpolated.
Writes <out>/load.parquet and <out>/temp.parquet (index: UTC hour; columns: zones A-K).
"""
import gzip
import io
import sys
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd

zips, isd, out = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
y0, y1 = int(sys.argv[4]), int(sys.argv[5])
out.mkdir(parents=True, exist_ok=True)

ZONE = {"WEST": "A", "GENESE": "B", "CENTRL": "C", "NORTH": "D", "MHK VL": "E", "CAPITL": "F", "HUD VL": "G",
        "MILLWD": "H", "DUNWOD": "I", "N.Y.C.": "J", "LONGIL": "K"}
STATION = {"A": "725280-14733", "B": "725290-14768", "C": "725190-14771", "D": "726223-94725", "E": "726227-94790",
           "F": "725180-14735", "G": "725036-14757", "H": "725037-94745", "I": "725037-94745", "J": "725030-14732",
           "K": "744865-14719"}

frames = []
for y in range(y0, y1 + 1):
    for m in range(1, 13):
        with zipfile.ZipFile(zips / f"{y}{m:02d}01palIntegrated_csv.zip") as z:
            for name in z.namelist():
                frames.append(pd.read_csv(io.BytesIO(z.read(name))))
d = pd.concat(frames, ignore_index=True)
d["local"] = pd.to_datetime(d["Time Stamp"], format="%m/%d/%Y %H:%M:%S")
d["utc"] = d["local"] + pd.to_timedelta(np.where(d["Time Zone"] == "EDT", 4, 5), unit="h")
comb = d[d["Name"] == "N.Y.C._LONGIL"]
parts = [d[d["Name"].isin(ZONE)].assign(zone=lambda x: x["Name"].map(ZONE))]
parts.append(comb.assign(zone="J", **{"Integrated Load": comb["Integrated Load"] * 2.5 / 3.5}))
parts.append(comb.assign(zone="K", **{"Integrated Load": comb["Integrated Load"] * 1.0 / 3.5}))
d = pd.concat(parts)
load = d.pivot_table(index="utc", columns="zone", values="Integrated Load", aggfunc="mean")[sorted(set(ZONE.values()))]
full = pd.date_range(load.index.min(), load.index.max(), freq="h")
print(f"load: {len(load)} hours of {len(full)}; missing per zone:", load.reindex(full).isna().sum().to_dict())
load = load.reindex(full).interpolate(limit=3)
load.index.name = "utc"
load.to_parquet(out / "load.parquet")

temps = {}
for z, s in STATION.items():
    rows = []
    for y in range(y0, y1 + 1):
        f = isd / f"{s}-{y}.gz"
        if not f.exists():
            continue
        x = pd.read_csv(io.BytesIO(gzip.decompress(f.read_bytes())), sep=r"\s+", header=None,
                        usecols=range(5), names=["y", "m", "d", "h", "t"])
        rows.append(x)
    x = pd.concat(rows)
    idx = pd.to_datetime(dict(year=x.y, month=x.m, day=x.d, hour=x.h))
    t = pd.Series(np.where(x.t == -9999, np.nan, x.t / 10.0), index=idx).groupby(level=0).mean()
    temps[z] = t
temp = pd.DataFrame(temps).reindex(pd.date_range(f"{y0}-01-01", f"{y1}-12-31 23:00", freq="h"))
print("temperature: missing hours per zone before filling:", temp.isna().sum().to_dict())
temp = temp.interpolate(limit=6, limit_area="inside")
print("after filling gaps of up to 6 h:", temp.isna().sum().to_dict())
temp.index.name = "utc"
temp.to_parquet(out / "temp.parquet")
