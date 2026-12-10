"""Historical PJM load by transmission zone: download from Data Miner and preparation.

PJM's terms allow internal use of Data Miner's data only and forbid redistributing it, or anything derived from it,
without a PJM membership (the guide's wording is quoted in docs/design.md). In this repository the files go under
data/, which git ignores. Do not commit them, the networks trained on them or the series those networks predict.

The feed is hrl_load_metered: one row per load area and hour, with the hour's beginning in UTC
(datetime_beginning_utc), a zone label, the load area and the load in MW. A query covers at most 366 days and returns
at most 50,000 rows, so `download` asks for one calendar year (UTC) at a time and pages through it.

The feed's zone labels change over the years. In the 2002-2019 data the load area AE (zone AECO) is labeled AEP in
2002 and CNCT in 2003-2014, DPL is labeled CNCT in 2003-2014, and JC, ME and PN are labeled GPU through 2014 (years in
Eastern time). `prepare` therefore assigns each row to a zone by its load area (LOAD_AREAS) and sums each zone's load
areas. Some load areas are split or renamed. On 1 June 2015 AEP is split into AEPAPT, AEPIMP, AEPKPT and AEPOPT (one
per operating company), PEP into PEPCO and SMECO, and DPL into DPLCO and EASTON. On 1 January 2017 AE is renamed AECO,
and from 1 June 2017 VMEU is reported as a load area of its own. RTO (PJM's total) is left out, and so is OVEC (in PJM
from 1 December 2018; 0.4 TWh in 2019), whose data are too short to train on.

The API needs a subscription key from apiportal.pjm.com, read from the environment variable PJM_DATAMINER_KEY and
sent in the Ocp-Apim-Subscription-Key header; this module neither prints it nor writes it to disk.

ZONES lists the zones, named as in neighbor_weights.csv.
"""
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import pandas as pd

API = "https://api.pjm.com/api/v1/hrl_load_metered"
KEY_VARIABLE = "PJM_DATAMINER_KEY"
FIELDS = ["datetime_beginning_utc", "zone", "load_area", "mw", "is_verified"]
ROWS_PER_PAGE = 50_000
LOAD_AREAS = {"AE": "AECO", "AECO": "AECO", "VMEU": "AECO", "BC": "BGE", "DPL": "DPL", "DPLCO": "DPL",
              "EASTON": "DPL", "JC": "JCPL", "PE": "PECO", "PEP": "PEPCO", "PEPCO": "PEPCO", "SMECO": "PEPCO",
              "PS": "PSEG", "RECO": "RECO", "ME": "METED", "PN": "PENELEC", "PLCO": "PPL", "UGI": "PPL",
              "OE": "ATSI", "PAPWR": "ATSI", "AP": "APS", "CE": "COMED", "DOM": "DOM", "AEP": "AEP",
              "AEPAPT": "AEP", "AEPIMP": "AEP", "AEPKPT": "AEP", "AEPOPT": "AEP", "DAY": "DAY", "DEOK": "DEOK",
              "DUQ": "DUQ", "EKPC": "EKPC"}
LEFT_OUT = {"RTO", "OVEC"}
ZONES = ["AECO", "BGE", "DPL", "JCPL", "PECO", "PEPCO", "PSEG", "RECO", "METED", "PENELEC", "PPL", "ATSI", "APS",
         "COMED", "DOM", "AEP", "DAY", "DEOK", "DUQ", "EKPC"]


def api_key() -> str:
    key = os.environ.get(KEY_VARIABLE, "").strip()
    if not key:
        raise RuntimeError(f"set the environment variable {KEY_VARIABLE} to a Data Miner API key "
                           "(apiportal.pjm.com)")
    return key


def fetch_page(params: dict, key: str, retries: int = 5) -> dict:
    """One page of hrl_load_metered as parsed JSON. When PJM returns status 429 (too many requests) or a 5xx error,
    waits (the Retry-After seconds, or 30 s more after each attempt) and retries, up to `retries` times."""
    url = API + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"Ocp-Apim-Subscription-Key": key, "Accept": "application/json"})
    for attempt in range(retries + 1):
        try:
            with urllib.request.urlopen(req, timeout=300) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if attempt == retries or not (e.code == 429 or e.code >= 500):
                raise
            time.sleep(retry_seconds(e.headers.get("Retry-After"), attempt))
    raise AssertionError("unreachable")


def retry_seconds(header, attempt: int) -> int:
    """Seconds to wait: Retry-After when it is a number of seconds, otherwise 30 s more after each attempt."""
    try:
        return max(1, int(header))
    except (TypeError, ValueError):
        return 30 * (attempt + 1)


def year_params(year: int, start_row: int) -> dict:
    return {"rowCount": ROWS_PER_PAGE, "startRow": start_row, "fields": ",".join(FIELDS),
            "datetime_beginning_utc": f"{year}-01-01 00:00 to {year}-12-31 23:59",
            "sort": "datetime_beginning_utc", "order": "asc"}


def fetch_year(year: int, key: str, pause: float = 10.0, fetch=fetch_page, log=print) -> pd.DataFrame:
    """Every row of one UTC calendar year, page by page, `pause` seconds apart."""
    rows, start = [], 1
    while True:
        page = fetch(year_params(year, start), key)
        items = page["items"]
        rows += items
        total = page.get("totalRows")
        log(f"  {year}: rows {start}-{start + len(items) - 1}" + (f" of {total}" if total is not None else ""))
        if len(items) < ROWS_PER_PAGE or (total is not None and len(rows) >= total):
            break
        start += ROWS_PER_PAGE
        time.sleep(pause)
    if total is not None and len(rows) != total:
        raise RuntimeError(f"{year}: got {len(rows)} rows, PJM reported {total}")
    return pd.DataFrame(rows, columns=FIELDS)


def file_name(year: int) -> str:
    return f"hrl_load_metered_{year}.csv"


def download(first_year: int, last_year: int, out_dir, pause: float = 10.0, fetch=fetch_page,
             verbose=True) -> list[Path]:
    """Download each year to out_dir as hrl_load_metered_<year>.csv (a file already in out_dir is not downloaded
    again, so the key is needed only when a year is missing)."""
    log = (lambda m: print(m, flush=True)) if verbose else (lambda m: None)
    d = Path(out_dir)
    d.mkdir(parents=True, exist_ok=True)
    paths = []
    for year in range(first_year, last_year + 1):
        p = d / file_name(year)
        if not p.exists():
            log(f"downloading {p.name}")
            part = p.with_name(p.name + ".part")
            fetch_year(year, api_key(), pause=pause, fetch=fetch, log=log).to_csv(part, index=False)
            part.rename(p)
            time.sleep(pause)
        paths.append(p)
    return paths


def read_year(path) -> pd.DataFrame:
    """One year's rows, with time as tz-naive UTC hour beginnings."""
    df = pd.read_csv(path)
    df["time"] = pd.to_datetime(df["datetime_beginning_utc"]).dt.tz_localize(None)
    return df


def prepare(raw_dir, first_year: int, last_year: int, max_interp_hours: int = 3) -> pd.DataFrame:
    """Hourly load (MW) by zone (ZONES), indexed by tz-naive UTC hour beginnings.

    A zone's load is the sum of its load areas' rows (LOAD_AREAS). A zone-hour of 0 MW or less is treated as missing;
    in the 2002-2019 data these are APS's hours until 1 April 2002 and RECO's until 1 March 2002 (Eastern time),
    before they joined PJM, and ATSI's first hour, 00:00 Eastern time on 1 June 2011. A zone's hours before its first
    positive load, including those before it joined PJM, are missing. Inside a zone's series, up to
    `max_interp_hours` hours of each gap are filled by linear interpolation (the first ones, if the gap is longer);
    the rest stay missing. An unknown load area, or a load area reported twice in one hour, is an error."""
    df = pd.concat([read_year(Path(raw_dir) / file_name(y)) for y in range(first_year, last_year + 1)])
    unknown = set(df["load_area"]) - set(LOAD_AREAS) - LEFT_OUT
    if unknown:
        raise ValueError(f"load areas not in LOAD_AREAS: {sorted(unknown)}")
    df = df[df["load_area"].isin(LOAD_AREAS)]
    if df.duplicated(["time", "load_area"]).any():
        raise ValueError("a load area is reported twice in the same hour")
    df = df.assign(zone=df["load_area"].map(LOAD_AREAS))
    load = df.pivot_table(index="time", columns="zone", values="mw", aggfunc="sum")
    load = load[[z for z in ZONES if z in load.columns]]
    load = load.where(load > 0)
    load = load.reindex(pd.date_range(load.index.min(), load.index.max(), freq="h"))
    if max_interp_hours > 0:
        load = load.interpolate(limit=max_interp_hours, limit_area="inside")
    load.index.name = "time"
    return load
