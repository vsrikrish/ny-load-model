"""Historical Ontario (IESO) load: download and preparation.

The sources are IESO's public hourly demand reports, one CSV per year:
- PUB_Demand_<YYYY>.csv (from 1 May 2002): Ontario Demand, which IESO defines as the "loads within Ontario which is
  supplied from the market plus all line losses incurred on the IESO-controlled grid", and Market Demand, which adds
  exports;
- PUB_DemandZonal_<YYYY>.csv (from 1 May 2003): demand in IESO's ten zones, with Ontario Demand, the zones' total and
  that total minus Ontario Demand. The zones do not sum to Ontario Demand (in 2019 the difference averaged 57 MW and
  ranged from -2,772 to +1,713 MW). In 35 hours, all in 2016, every zone reads 0; `prepare` treats those hours as
  missing. The zones' levels shift: Ottawa's mean load drops from 1,264 MW in 2012 to 932 MW in 2013 as East's rises,
  and the two shift again in 2018, likely as load is reassigned between them. Bruce, the zone around the nuclear
  station, is often slightly negative.
Each file has three comment lines starting with a backslash, then one row per date and hour ending (1-24) in Eastern
Standard Time all year, so every day has 24 rows. Load supplied by generators outside IESO's market is not in either
report.

IESO's website terms of use (read 2026-12-09) license the reports for use and reproduction if each copy carries
IESO's copyright notice and a reference to those terms.
"""
import urllib.request
from pathlib import Path

import pandas as pd

URLS = {"ontario": "https://reports-public.ieso.ca/public/Demand/PUB_Demand_{year}.csv",
        "zonal": "https://reports-public.ieso.ca/public/DemandZonal/PUB_DemandZonal_{year}.csv"}
FIRST_YEAR = {"ontario": 2002, "zonal": 2003}
ZONES = ["Northwest", "Northeast", "Ottawa", "East", "Toronto", "Essa", "Bruce", "Southwest", "Niagara", "West"]
EST_OFFSET = pd.Timedelta(hours=5)


def file_name(kind: str, year: int) -> str:
    return URLS[kind].format(year=year).rsplit("/", 1)[1]


def download(kind: str, first_year: int, last_year: int, out_dir, verbose=True) -> list[Path]:
    """Download one report ("ontario" or "zonal") for each year to out_dir (a file already in out_dir is not
    downloaded again)."""
    if kind not in URLS:
        raise ValueError(f"kind must be one of {sorted(URLS)}")
    if first_year < FIRST_YEAR[kind]:
        raise ValueError(f"IESO's {kind} report starts in {FIRST_YEAR[kind]}")
    d = Path(out_dir)
    d.mkdir(parents=True, exist_ok=True)
    paths = []
    for year in range(first_year, last_year + 1):
        p = d / file_name(kind, year)
        if not p.exists():
            if verbose:
                print(f"downloading {p.name}", flush=True)
            part = p.with_name(p.name + ".part")
            urllib.request.urlretrieve(URLS[kind].format(year=year), part)
            part.rename(p)
        paths.append(p)
    return paths


def read_year(path) -> pd.DataFrame:
    """One report as a frame indexed by hour-beginning UTC time (tz-naive), with the report's load columns."""
    df = pd.read_csv(path, comment="\\")
    df.columns = [c.strip() for c in df.columns]
    hour = pd.to_numeric(df["Hour"]).astype(int)
    if not hour.between(1, 24).all():
        raise ValueError(f"{path}: hours outside 1-24")
    # hour ending h in EST began at h-1:00 EST, which is 5 hours behind UTC
    time = pd.to_datetime(df["Date"]) + pd.to_timedelta(hour - 1, unit="h") + EST_OFFSET
    out = df.drop(columns=["Date", "Hour"]).apply(pd.to_numeric, errors="coerce")
    out.index = pd.DatetimeIndex(time, name="time")
    return out


def prepare(raw_dir, first_year: int, last_year: int, kind: str = "ontario", max_interp_hours: int = 3) -> pd.DataFrame:
    """Hourly load (MW) in UTC: tz-naive index (hour beginning). kind "ontario": one column, ON (Ontario Demand);
    "zonal": the ten zones (ZONES). Up to `max_interp_hours` hours of each gap are filled by linear interpolation
    (the first ones, if the gap is longer); the rest stay missing."""
    frames = [read_year(Path(raw_dir) / file_name(kind, y)) for y in range(first_year, last_year + 1)]
    df = pd.concat(frames)
    if df.index.duplicated().any():
        raise ValueError("repeated hours across the yearly reports")
    if kind == "ontario":
        load = df[["Ontario Demand"]].rename(columns={"Ontario Demand": "ON"})
    else:
        load = df[ZONES].copy()
        load[(load == 0).all(axis=1)] = float("nan")       # hours in which every zone reads 0
    load = load.reindex(pd.date_range(load.index.min(), load.index.max(), freq="h"))
    if max_interp_hours > 0:
        load = load.interpolate(limit=max_interp_hours, limit_area="inside")
    load.index.name = "time"
    return load
