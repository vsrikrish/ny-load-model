"""Historical ISO-NE zonal load: download and preparation.

The source is ISO New England's SMD hourly data, one workbook per year, with a sheet for each of the eight load zones
and one for the system. Each sheet has one row per local date and hour ending (1-24) in Eastern prevailing time. The
load is the real-time demand column (DEMAND to 2015, RT_Demand from 2016), which the 2019 workbook's Notes sheet
defines as "Non-PTF Demand for wholesale market settlement from revenue quality metering ... the sum of
non-dispatchable load assets, station service load assets, and unmetered load assets. Starting on June 1, 2018, this
total also includes the grossed up demand response value." The eight zones sum to the system sheet's demand in every
year 2003-2019.

Every day has 24 rows, including the two DST days. Hour ending 2 matches no clock hour in spring and two in fall: in
2003-2015 it is 0 on the spring day and the sum of the two repeated hours on the fall day; from 2016 it is
interpolated in spring and averaged in fall. `prepare` drops hour ending 2 on both days. In spring the other 23 rows
cover the day; in fall the two clock hours it combined are interpolated from hours ending 1 and 3.

The 2003 file starts on 1 March 2003. The sheets for SEMA, WCMA and NEMA are named SEMASS, WCMASS and NEMASSBOST
before 2016; this module uses the later names.
"""
import urllib.request
from pathlib import Path

import pandas as pd

ZONES = ["ME", "NH", "VT", "CT", "RI", "SEMA", "WCMA", "NEMA"]
OLD_NAMES = {"SEMASS": "SEMA", "WCMASS": "WCMA", "NEMASSBOST": "NEMA"}
TIMEZONE = "America/New_York"
BASE = "https://www.iso-ne.com/static-assets/documents/"
# where each year's workbook is posted (from ISO Express's zonal information list, 2026-12-09)
PATHS = {y: f"markets/hstdata/znl_info/hourly/{y}_smd_hourly.xls" for y in range(2003, 2014)} | {
    2014: "2015/05/2014_smd_hourly.xls",
    2015: "2015/02/smd_hourly.xls",
    2016: "2016/02/smd_hourly.xls",
    2017: "2017/02/2017_smd_hourly.xlsx",
    2018: "2018/02/2018_smd_hourly.xlsx",
    2019: "2019/02/2019_smd_hourly.xlsx",
}


def file_name(year: int) -> str:
    return f"{year}_smd_hourly.{PATHS[year].rsplit('.', 1)[1]}"


def download(first_year: int, last_year: int, out_dir, verbose=True) -> list[Path]:
    """Download the yearly workbooks to out_dir (a file already in out_dir is not downloaded again)."""
    missing = [y for y in range(first_year, last_year + 1) if y not in PATHS]
    if missing:
        raise ValueError(f"no ISO-NE SMD hourly file listed for {missing} (have {min(PATHS)}-{max(PATHS)})")
    d = Path(out_dir)
    d.mkdir(parents=True, exist_ok=True)
    paths = []
    for year in range(first_year, last_year + 1):
        p = d / file_name(year)
        if not p.exists():
            if verbose:
                print(f"downloading {p.name}", flush=True)
            part = p.with_name(p.name + ".part")
            urllib.request.urlretrieve(BASE + PATHS[year], part)
            part.rename(p)
        paths.append(p)
    return paths


def read_year(path) -> pd.DataFrame:
    """One workbook as a long frame: date, hour ending, zone, load (MW)."""
    book = pd.read_excel(path, sheet_name=None)
    frames = []
    for sheet, df in book.items():
        zone = OLD_NAMES.get(sheet.strip(), sheet.strip())
        if zone not in ZONES:
            continue
        load_col = next(c for c in df.columns if str(c).upper() in ("RT_DEMAND", "DEMAND"))
        frames.append(pd.DataFrame({"date": pd.to_datetime(df.iloc[:, 0]).dt.normalize(),
                                    "hour_ending": pd.to_numeric(df.iloc[:, 1]).astype(int),
                                    "zone": zone, "load": pd.to_numeric(df[load_col], errors="coerce")}))
    found = {f["zone"].iloc[0] for f in frames}
    if found != set(ZONES):
        raise ValueError(f"{path}: zones {sorted(set(ZONES) - found)} not found")
    return pd.concat(frames, ignore_index=True)


def day_lengths(dates: pd.Series, timezone: str = TIMEZONE) -> pd.Series:
    """Hours in each local date (23 on the spring DST day, 25 on the fall one, 24 otherwise)."""
    start = dates.dt.tz_localize(timezone)
    end = (dates + pd.Timedelta(days=1)).dt.tz_localize(timezone)
    return ((end - start).dt.total_seconds() / 3600).round().astype(int)


def to_utc(long: pd.DataFrame, timezone: str = TIMEZONE) -> pd.DataFrame:
    """Hour-beginning UTC times for rows labeled by local date and hour ending (1-24), 24 rows per day.

    On a DST day the row for hour ending 2 is dropped. Each other row begins (hour ending - 1) hours after local
    midnight, plus, from hour ending 3 on a DST day, the day's length minus 24: -1 h in spring (the hour ending 03:00
    EDT began at 01:00 EST) and +1 h in fall (after the repeated hour)."""
    length = day_lengths(long["date"], timezone)
    dst = length != 24
    out = long[~(dst & (long["hour_ending"] == 2))].copy()
    length, dst = length[out.index], dst[out.index]
    shift = (length - 24).where(dst & (out["hour_ending"] >= 3), 0)
    midnight = out["date"].dt.tz_localize(timezone).dt.tz_convert("UTC").dt.tz_localize(None)
    out["time"] = midnight + pd.to_timedelta(out["hour_ending"] - 1 + shift, unit="h")
    return out


def prepare(raw_dir, first_year: int, last_year: int, max_interp_hours: int = 3) -> pd.DataFrame:
    """Hourly load (MW) by zone in UTC: tz-naive index (hour beginning), columns ZONES. Up to `max_interp_hours`
    hours of each gap are filled by linear interpolation (the first ones, if the gap is longer); the rest stay
    missing."""
    long = pd.concat([read_year(Path(raw_dir) / file_name(y)) for y in range(first_year, last_year + 1)],
                     ignore_index=True)
    long = to_utc(long)
    if long.duplicated(["time", "zone"]).any():
        raise ValueError("two rows for one zone and hour after converting to UTC")
    load = long.pivot(index="time", columns="zone", values="load")[ZONES]
    load = load.reindex(pd.date_range(load.index.min(), load.index.max(), freq="h"))
    if max_interp_hours > 0:
        load = load.interpolate(limit=max_interp_hours, limit_area="inside")
    load.index.name = "time"
    return load
