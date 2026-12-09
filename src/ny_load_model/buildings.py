"""Building electrification: the electricity added by an upgrade package, by NYISO zone, at full adoption.

The training data are NREL's End-Use Load Profiles for the U.S. building stock, as aggregates over the NYISO region
for each building type (2018 weather, 15-minute steps):
- residential: ResStock 2024 release 2 (AMY2018), default upgrade 1, ENERGY STAR air-source heat pump with
  electric backup;
- commercial: ComStock 2024 release 1 (AMY2018), default upgrade 32, heat pump rooftop units or heat pump boilers
  with economizer, demand-controlled ventilation and energy recovery (HVAC measures only).

The target is the package's electricity increase over the baseline stock, -(electricity savings), summed over
building types: the load added if every building in the NYISO region took the package. One network per sector maps
temperature and calendar to that increase. It is trained on a NY temperature weighted by each zone's share of the
increase (allocation.zone_shares) and applied zone by zone: a zone's load is its scale times the network's output
for that zone's own temperature. Each zone's scale is set after training so that the zone's 2018 total over the
target period equals NREL's for the counties in it (allocation.zone_target). Using a zone's share as its scale would
count the zone's climate twice, since the share already reflects the zone's 2018 weather and the network then
responds to the zone's temperature (docs/design.md, "Zone shares of the building load").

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


def _download_first(urls_and_dests, verbose=True):
    """Download the first of the URLs that exists on the server to its destination, unless a complete copy is there
    already (a file counts as complete when its size equals the server's Content-Length). Returns the destination, or
    None if the server has none of the URLs."""
    for url, dest in urls_and_dests:
        size = _content_length(url)
        if size is None:
            continue
        if dest.exists() and dest.stat().st_size == size:
            return dest
        if verbose:
            print(f"downloading {dest.name} ({size / 1e6:.0f} MB)", flush=True)
        dest.parent.mkdir(parents=True, exist_ok=True)
        part = dest.with_suffix(".part")
        urllib.request.urlretrieve(url, part)
        if part.stat().st_size != size:
            raise IOError(f"{dest.name}: got {part.stat().st_size} bytes, expected {size}")
        part.rename(dest)
        return dest
    return None


def download_aggregates(stock: str, upgrade: int, cache_dir, building_types=None, verbose=True) -> list[Path]:
    """Download the NYISO aggregates of one upgrade to <cache_dir>/<stock>/upgrade=<n>/; skip complete files."""
    out = Path(cache_dir) / stock / f"upgrade={upgrade}"
    paths = []
    for bt in building_types or BUILDING_TYPES[stock]:
        names = aggregate_names(upgrade, bt)
        dest = _download_first([(aggregate_url(stock, upgrade, n), out / n) for n in names], verbose)
        if dest is None:
            raise FileNotFoundError(f"no aggregate for {stock} upgrade {upgrade}, {bt}: tried {names}")
        paths.append(dest)
    return paths


def annual_names(upgrade: int) -> list[str]:
    """Candidate names of New York's metadata-and-annual-results file (upgrade 0 is the baseline stock)."""
    if upgrade == 0:
        return ["NY_baseline_metadata_and_annual_results.parquet"]
    return [f"NY_upgrade{upgrade:02d}_metadata_and_annual_results.parquet",
            f"NY_upgrade{upgrade}_metadata_and_annual_results.parquet"]


def download_annual(stock: str, upgrade: int, cache_dir, verbose=True) -> Path:
    """Download New York's per-building annual results for one upgrade (0: baseline) to <cache_dir>/<stock>/annual/.

    ResStock's files hold annual totals; ComStock's also hold monthly electricity consumption."""
    names = annual_names(upgrade)
    urls = [(f"{OEDI}/{RELEASES[stock]}/metadata_and_annual_results/by_state/state%3DNY/parquet/{n}",
             Path(cache_dir) / stock / "annual" / n) for n in names]
    dest = _download_first(urls, verbose)
    if dest is None:
        raise FileNotFoundError(f"no New York annual results for {stock} upgrade {upgrade}: tried {names}")
    return dest


WINTER_MONTHS = ("jan", "feb", "dec")


def county_increase(stock: str, upgrade_file, baseline_file=None) -> pd.DataFrame:
    """Electricity an upgrade adds in each New York county (NYISO region) at full adoption, summed over NREL's sample
    buildings with their weights.

    Columns (MWh in 2018): annual_mwh (all end uses), heating_mwh (the heating end uses), winter_mwh (all end uses,
    January, February and December; ComStock only, from the upgrade's and the baseline's monthly consumption, so
    `baseline_file` is needed). Counties are named as in the Census county files (without " County")."""
    u = pd.read_parquet(upgrade_file)
    if "in.iso_rto_region" in u.columns:
        u = u[u["in.iso_rto_region"] == "NYISO"]
    county = u["in.county_name"].str.replace(" County", "").str.replace("NY, ", "")
    w = u["weight"].astype(float)
    if stock == "resstock":
        heating_cols = [c for c in u.columns
                        if c.startswith("out.electricity.heating") and c.endswith(".energy_consumption.kwh.savings")]
        total, heating = u[SAVINGS], u[heating_cols].sum(axis=1)
    else:
        total, heating = u["out.electricity.total.energy_savings"], u["out.electricity.heating.energy_savings"]
    out = pd.DataFrame({"annual_mwh": (-total.fillna(0) * w / 1000).groupby(county).sum(),
                        "heating_mwh": (-heating.fillna(0) * w / 1000).groupby(county).sum()})
    out["winter_mwh"] = np.nan
    if stock == "comstock":
        if baseline_file is None:
            raise ValueError("ComStock's winter increase needs the baseline file")
        months = [f"out.electricity.total.{m}.energy_consumption..kwh" for m in WINTER_MONTHS]
        b = pd.read_parquet(baseline_file, columns=months).reindex(u.index)
        if b.isna().any().any():
            raise ValueError("buildings missing from the baseline file")
        winter = (u[months].to_numpy() - b.to_numpy()).sum(axis=1)
        out["winter_mwh"] = pd.Series(winter * w.to_numpy() / 1000, index=u.index).groupby(county).sum()
    out.index.name = "county"
    return out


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


NREL_YEAR = 2018                    # the weather year of the AMY2018 releases


def target_hours(months=None, year=NREL_YEAR) -> pd.DatetimeIndex:
    """The hours of `year` in New York standard time, in the given months (all if None), as UTC hour starts."""
    local = pd.date_range(f"{year}-01-01", f"{year}-12-31 23:00", freq="h")
    local = local[~((local.month == 2) & (local.day == 29))]
    if months is not None:
        local = local[local.month.isin(list(months))]
    return local + pd.Timedelta(hours=STANDARD_OFFSET_HOURS)


@dataclass
class SectorModel:
    stock: str
    upgrade: int
    zone_shares: pd.Series                       # zone -> share of the added load (sums to 1); weights temperature
    ensemble: networks.Ensemble = None
    info: dict = field(default_factory=dict)
    zone_scale: pd.Series = None                 # zone -> multiplier of the network's output (None: zone_shares)

    @classmethod
    def fit(cls, stock, upgrade, increase: pd.Series, temp: pd.DataFrame, zone_target: pd.Series,
            target_months=None, seeds=networks.SEEDS, verbose=True):
        """Train on the hours where the increase (from read_increase) and the zonal temperature overlap, then scale
        each zone so its total over the target period of 2018 equals zone_target (MWh; allocation.zone_target)."""
        target = zone_target.reindex(ZONES).fillna(0.0).astype(float)
        self = cls(stock, int(upgrade), target / target.sum())
        t = weighted(temp[ZONES], self.zone_shares)
        X = build_features(t).join(increase.rename("y"), how="inner").dropna()
        if X.empty:
            raise ValueError("no hours where the building data and the temperature overlap (2018 is needed)")
        if verbose:
            print(f"{stock} upgrade {upgrade}: {len(X):,} hours, {X['y'].sum() / 1e6:.1f} TWh at full adoption",
                  flush=True)
        self.ensemble = networks.Ensemble(feature_names(), ["y"])
        self.ensemble.fit(X, X, seeds=seeds, verbose=verbose)
        self.calibrate(temp, target, target_months)
        hours = target_hours(target_months)
        y = increase.reindex(hours)
        self.info = dict(train_hours=len(X), train_twh=float(X["y"].sum() / 1e6),
                         train_start=str(X.index.min()), train_end=str(X.index.max()),
                         target_months=None if target_months is None else list(target_months),
                         target_twh=float(target.sum() / 1e6),
                         target_period_twh_aggregates=float(y.sum() / 1e6),
                         fitted_2018_twh=float(self.predict(temp, target_hours()).to_numpy().sum() / 1e6))
        if verbose:
            print(f"  scales {self.zone_scale.round(3).to_dict()}; 2018 at full adoption "
                  f"{self.info['fitted_2018_twh']:.2f} TWh (NREL {self.info['train_twh']:.2f})", flush=True)
        return self

    def calibrate(self, temp: pd.DataFrame, zone_target: pd.Series, target_months=None):
        """Set each zone's scale to its target (MWh over the target period of 2018) divided by the network's output
        for the zone's own temperature, summed over those hours."""
        hours = target_hours(target_months)
        out = self._unscaled(temp, hours).sum()
        if (out <= 0).any():
            raise ValueError(f"the network adds no load over the target period in zones {list(out[out <= 0].index)}")
        self.zone_scale = zone_target.reindex(ZONES).astype(float) / out
        return self.zone_scale

    def _unscaled(self, temp, times=None, calendar_year=None) -> pd.DataFrame:
        out = {}
        for z in ZONES:
            X = build_features(temp[z], times, calendar_year)
            if X.isna().any().any():
                raise ValueError(f"missing temperature in zone {z} for some of the requested hours")
            out[z] = self.ensemble.predict(X)["y"]
        return pd.DataFrame(out)

    def predict(self, temp: pd.DataFrame, times=None, calendar_year=None) -> pd.DataFrame:
        """Hourly load added at full adoption (MW) by zone: the zone's scale times the network's output for the
        zone's own temperature."""
        scale = self.zone_shares if self.zone_scale is None else self.zone_scale
        return self._unscaled(temp, times, calendar_year) * scale

    def save(self, path):
        scale = self.zone_shares if self.zone_scale is None else self.zone_scale
        networks.save(self, path, dict(kind="buildings", stock=self.stock, upgrade=self.upgrade,
                                       release=RELEASES[self.stock], features=self.ensemble.features,
                                       zone_shares=self.zone_shares.round(6).to_dict(),
                                       zone_scale=scale.round(6).to_dict(),
                                       seeds=len(self.ensemble.models), **self.info))

    @staticmethod
    def load(path) -> "SectorModel":
        return networks.load(path)
