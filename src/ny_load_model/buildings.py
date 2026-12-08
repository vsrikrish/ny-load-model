"""Building electrification: the electricity added by an upgrade package, by NYISO zone, at full adoption.

The training data are NREL's End-Use Load Profiles for the U.S. building stock, as aggregates over the NYISO region
for each building type (2018 weather, 15-minute steps):
- residential: ResStock 2024 release 2 (AMY2018), default upgrade 1, ENERGY STAR air-source heat pump with
  electric backup;
- commercial: ComStock 2024 release 1 (AMY2018), default upgrade 32, heat pump rooftop units or heat pump boilers
  with economizer, demand-controlled ventilation and energy recovery (HVAC measures only).

The target is the package's electricity increase over the baseline stock, -(electricity savings), summed over
building types: the load added if every building in the NYISO region took the package. One network per sector maps
temperature and calendar to that increase. It is trained on a stock-weighted NY temperature (each zone weighted by
its share of the sector's load) and applied zone by zone: a zone's load is its share times the network's output for
that zone's own temperature.

NREL timestamps are local standard time (UTC-5 all year: the 2018 files have 02:15 on 11 March and a single 01:15
on 4 November) and mark the end of each 15-minute step (the first is 00:15 on 1 January).
"""
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

from . import networks
from .timefeatures import DOW_COLUMNS, ZONES, calendar_features, same_position
from .weather import previous_mean, weighted

OEDI = ("https://oedi-data-lake.s3.amazonaws.com/nrel-pds-building-stock/"
        "end-use-load-profiles-for-us-building-stock")
RELEASES = {"resstock": "2024/resstock_amy2018_release_2", "comstock": "2024/comstock_amy2018_release_1"}
DEFAULT_UPGRADE = {"resstock": 1, "comstock": 32}
BUILDING_TYPES = {
    "resstock": ["mobile_home", "single-family_detached", "single-family_attached",
                 "multi-family_with_2_-_4_units", "multi-family_with_5plus_units"],
    "comstock": ["fullservicerestaurant", "hospital", "largehotel", "largeoffice", "mediumoffice", "outpatient",
                 "primaryschool", "quickservicerestaurant", "retailstandalone", "retailstripmall",
                 "secondaryschool", "smallhotel", "smalloffice", "warehouse"],
}
SAVINGS = "out.electricity.total.energy_consumption.kwh.savings"
STANDARD_OFFSET_HOURS = 5           # New York standard time is UTC-5


def aggregate_names(upgrade: int, building_type: str) -> list[str]:
    """Candidate file names. The releases write upgrades below 10 differently (ResStock up01-, ComStock up1-, per
    the 2024 ResStock release README), so both spellings are tried."""
    return [f"up{upgrade:02d}-nyiso-{building_type}.csv", f"up{upgrade}-nyiso-{building_type}.csv"]


def aggregate_url(stock: str, upgrade: int, name: str) -> str:
    return (f"{OEDI}/{RELEASES[stock]}/timeseries_aggregates/by_iso_rto_region/"
            f"upgrade%3D{upgrade}/iso_rto_region%3DNYISO/{name}")


def _content_length(url: str):
    req = urllib.request.Request(url, method="HEAD")
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return int(r.headers.get("Content-Length", -1))
    except urllib.error.HTTPError as e:
        if e.code in (403, 404):
            return None
        raise


def download_aggregates(stock: str, upgrade: int, cache_dir, building_types=None, verbose=True) -> list[Path]:
    """Download the NYISO aggregates of one upgrade to <cache_dir>/<stock>/upgrade=<n>/; skip complete files.

    A file counts as complete when its size equals the server's Content-Length."""
    out = Path(cache_dir) / stock / f"upgrade={upgrade}"
    out.mkdir(parents=True, exist_ok=True)
    paths = []
    for bt in building_types or BUILDING_TYPES[stock]:
        for name in aggregate_names(upgrade, bt):
            url = aggregate_url(stock, upgrade, name)
            size = _content_length(url)
            if size is None:
                continue
            dest = out / name
            if dest.exists() and dest.stat().st_size == size:
                paths.append(dest)
                break
            if verbose:
                print(f"downloading {name} ({size / 1e6:.0f} MB)", flush=True)
            part = dest.with_suffix(".part")
            urllib.request.urlretrieve(url, part)
            if part.stat().st_size != size:
                raise IOError(f"{name}: got {part.stat().st_size} bytes, expected {size}")
            part.rename(dest)
            paths.append(dest)
            break
        else:
            raise FileNotFoundError(f"no aggregate for {stock} upgrade {upgrade}, {bt}: tried "
                                    f"{aggregate_names(upgrade, bt)}")
    return paths


def read_increase(paths) -> pd.Series:
    """Hourly electricity increase (MW, positive = more load) summed over the given aggregate files, in UTC hours.

    Each 15-minute step ending at t (local standard time) belongs to the hour starting at the floor of t - 15 min.
    Hours that do not have all four steps (at the ends of the year) are dropped."""
    total = None
    for p in paths:
        d = pd.read_csv(p, usecols=["timestamp", SAVINGS])
        t = pd.to_datetime(d["timestamp"])
        hour = (t - pd.Timedelta(minutes=15)).dt.floor("h") + pd.Timedelta(hours=STANDARD_OFFSET_HOURS)
        s = d[SAVINGS].groupby(hour.to_numpy()).agg(["sum", "count"])
        s = s.loc[s["count"] == 4, "sum"]
        total = s if total is None else total.add(s, fill_value=np.nan)
    out = -total.dropna() / 1000.0             # kWh in one hour = kW average; / 1000 = MW
    out.index = pd.DatetimeIndex(out.index, name="time")
    out.name = "increase_MW"
    return out


def feature_names() -> list[str]:
    return ["hour", "day_of_year", "T2C", "T24"] + DOW_COLUMNS + ["holiday"]


def build_features(t2c: pd.Series, times=None, calendar_year=None) -> pd.DataFrame:
    """Inputs from one temperature series (UTC, hourly; pass the whole record so the first hours have a previous
    day) for the hours `times`."""
    frame = pd.DataFrame({"T2C": t2c})
    frame["T24"] = previous_mean(frame[["T2C"]])["T2C"]
    times = frame.index if times is None else pd.DatetimeIndex(times)
    X = frame.reindex(times)
    cal = calendar_features(times if calendar_year is None else same_position(times, calendar_year))
    cal.index = times
    return pd.concat([cal, X], axis=1)


@dataclass
class SectorModel:
    stock: str
    upgrade: int
    zone_shares: pd.Series                       # zone -> share of the sector's load (sums to 1)
    ensemble: networks.Ensemble = None
    info: dict = field(default_factory=dict)

    @classmethod
    def fit(cls, stock, upgrade, increase: pd.Series, temp: pd.DataFrame, zone_shares: pd.Series,
            seeds=networks.SEEDS, verbose=True):
        """Train on the hours where the increase (from read_increase) and the zonal temperature overlap."""
        self = cls(stock, int(upgrade), zone_shares.reindex(ZONES).fillna(0.0) / zone_shares.sum())
        t = weighted(temp[ZONES], self.zone_shares)
        X = build_features(t).join(increase.rename("y"), how="inner").dropna()
        if X.empty:
            raise ValueError("no hours where the building data and the temperature overlap (2018 is needed)")
        if verbose:
            print(f"{stock} upgrade {upgrade}: {len(X):,} hours, {X['y'].sum() / 1e6:.1f} TWh at full adoption",
                  flush=True)
        self.ensemble = networks.Ensemble(feature_names(), ["y"])
        self.ensemble.fit(X, X, seeds=seeds, verbose=verbose)
        self.info = dict(train_hours=len(X), train_twh=float(X["y"].sum() / 1e6),
                         train_start=str(X.index.min()), train_end=str(X.index.max()))
        return self

    def predict(self, temp: pd.DataFrame, times=None, calendar_year=None) -> pd.DataFrame:
        """Hourly load added at full adoption (MW) by zone: share of the zone times the network's output for the
        zone's own temperature."""
        out = {}
        for z in ZONES:
            X = build_features(temp[z], times, calendar_year)
            if X.isna().any().any():
                raise ValueError(f"missing temperature in zone {z} for some of the requested hours")
            out[z] = self.zone_shares[z] * self.ensemble.predict(X)["y"]
        return pd.DataFrame(out)

    def save(self, path):
        networks.save(self, path, dict(kind="buildings", stock=self.stock, upgrade=self.upgrade,
                                       release=RELEASES[self.stock], features=self.ensemble.features,
                                       zone_shares=self.zone_shares.round(6).to_dict(),
                                       seeds=len(self.ensemble.models), **self.info))

    @staticmethod
    def load(path) -> "SectorModel":
        return networks.load(path)
