"""PJM's hourly total load from FERC Form 714: download and preparation.

FERC Form 714 (Annual Electric Balancing Authority Area and Planning Area Report) includes each planning area's hourly
demand. FERC publishes the filings; Catalyst Cooperative's Public Utility Data Liberation project (PUDL) publishes their
hourly demand as one table, `out_ferc714__hourly_planning_area_demand`, under the Creative Commons Attribution 4.0
license, which requires attribution. `download` fetches that table from PUDL's release v2026.12.0 (161 MB), and
`prepare` takes PJM's rows (FERC respondent 230, PJM Interconnection, LLC) and their `demand_reported_mwh`.

PUDL converts each hour to UTC as Eastern Standard Time. PUDL's hours are right through 2015, but from 2016 PJM's hours
are in prevailing Eastern time, so in daylight saving time PUDL's hours are one hour late: in July 2016 and July 2017
they match EIA-930's PJM demand, which EIA gives in UTC, best when moved one hour earlier, and in January 2017 as they
are. `prepare` therefore reads the 2016 and later hours as prevailing Eastern time. On the day the clocks go forward,
the row for 02:00, which prevailing time does not have, is dropped. On the day they go back, the row for 01:00, which
prevailing time has twice, is dropped, and the two UTC hours it could belong to are interpolated. Read this way, the
series matches PJM's own metered load by transmission zone (`pjm.py`, checked inside the lab), apart from May 2018 and
OVEC's load from 1 December 2018, when OVEC joined PJM. In January to May 2015 the monthly totals are 6% to 21% below
the same months of 2014 and 2016, and October 2015 is also low, so 2015 should not be used.
"""
import urllib.request
from pathlib import Path

import pandas as pd

PUDL_VERSION = "v2026.12.0"
TABLE = "out_ferc714__hourly_planning_area_demand"
URL = f"https://s3.us-west-2.amazonaws.com/pudl.catalyst.coop/{PUDL_VERSION}/{TABLE}.parquet"
PJM_RESPONDENT = 230                 # respondent_id_ferc714_csv: PJM Interconnection, LLC
PREVAILING_FROM = 2016               # first year whose hours are in prevailing Eastern time
EASTERN = "America/New_York"
EST_OFFSET = pd.Timedelta(hours=5)


def file_name() -> str:
    return f"{TABLE}.parquet"


def download(out_dir, verbose=True) -> Path:
    """Download PUDL's table to out_dir (not downloaded again if it is already there)."""
    d = Path(out_dir)
    d.mkdir(parents=True, exist_ok=True)
    p = d / file_name()
    if not p.exists():
        if verbose:
            print(f"downloading {p.name} from PUDL {PUDL_VERSION}", flush=True)
        part = p.with_name(p.name + ".part")
        urllib.request.urlretrieve(URL, part)
        part.rename(p)
    return p


def to_utc(pudl_utc: pd.DatetimeIndex) -> pd.DatetimeIndex:
    """UTC hour beginning (tz-naive) for PJM's rows: PUDL's time through 2015; from 2016, the clock time PUDL read
    as Eastern Standard Time (its UTC minus 5 hours), read instead as prevailing Eastern time. Hours that prevailing
    time does not have, or has twice, become NaT."""
    clock = pudl_utc - EST_OFFSET
    later = clock.year >= PREVAILING_FROM
    prevailing = (clock[later].tz_localize(EASTERN, ambiguous="NaT", nonexistent="NaT")
                  .tz_convert("UTC").tz_localize(None))
    out = pudl_utc.to_numpy().copy()
    out[later] = prevailing.to_numpy()
    return pd.DatetimeIndex(out, name="time")


def prepare(raw_dir, first_year: int, last_year: int, max_interp_hours: int = 3) -> pd.DataFrame:
    """PJM's hourly load (MW) in UTC: tz-naive index (hour beginning), one column, PJM. A load of 0 MW or less is
    treated as missing. Inside the series, up to `max_interp_hours` hours of each gap are filled by linear
    interpolation (the first ones, if the gap is longer); the rest stay missing."""
    df = pd.read_parquet(Path(raw_dir) / file_name(), columns=["respondent_id_ferc714_csv", "datetime_utc",
                                                               "demand_reported_mwh"],
                         filters=[("respondent_id_ferc714_csv", "==", PJM_RESPONDENT)])
    if df.empty:
        raise ValueError(f"no rows for FERC respondent {PJM_RESPONDENT} (PJM)")
    time = to_utc(pd.DatetimeIndex(df["datetime_utc"]).as_unit("ns"))
    load = pd.Series(df["demand_reported_mwh"].to_numpy(dtype=float), index=time, name="PJM")
    load = load[load.index.notna()]
    if load.index.duplicated().any():
        raise ValueError("PJM's FERC 714 series has repeated hours")
    load = load.sort_index()
    load = load[(load.index.year >= first_year) & (load.index.year <= last_year)]
    load = load.where(load > 0)
    load = load.reindex(pd.date_range(load.index.min(), load.index.max(), freq="h"))
    if max_interp_hours > 0:
        load = load.interpolate(limit=max_interp_hours, limit_area="inside")
    out = load.to_frame("PJM")
    out.index.name = "time"
    return out
