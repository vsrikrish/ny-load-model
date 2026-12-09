"""Where each component's load goes: zone shares and each bus's share of its zone (participation factors).

- Baseline: acorn-julia's `baseline_load_to_bus` (src/python/load_model_multizone.py): each bus takes its zone's load
  in proportion to its load in NPCC's 2019 network (npcc_new.csv, sumLoadP0); in a zone whose buses all have zero
  load, every bus gets 0.01, i.e. an equal share. Buses with a zero share are left out.
- Residential and commercial: the electricity an upgrade adds in each county (county_increase.csv, from NREL's
  per-building annual results for New York), spread over buses as acorn-julia's `assign_loads_to_bus` spreads it
  (county_buses.csv). A zone's target is the sum over its buses.

The target period is the whole of 2018 for ResStock and January, February and December 2018 for ComStock. ComStock's
annual increase is the heat pumps' added heating load minus their cooling and fan savings (and, in upgrade 31,
lighting savings); upgrade 31 saves more than it adds over the year, so its annual increase in New York is negative.
A county's increase over its target period can be negative (with ComStock upgrade 31, New York County and five others
are negative in winter). Such a county lowers its buses' targets, and a bus whose target is zero or negative gets no
share of its zone.

acorn-julia instead splits each building type's statewide load over counties by their number of NREL sample
buildings of that type, so a county's share does not depend on how much its buildings add compared with buildings of
the same type in other counties. See data/PROVENANCE.md for where each file comes from.
"""
from importlib import resources

import pandas as pd

from .buildings import DEFAULT_UPGRADE
from .timefeatures import ZONES

TARGET_COLUMN = {"resstock": "annual_mwh", "comstock": "winter_mwh"}
TARGET_MONTHS = {"resstock": None, "comstock": (1, 2, 12)}       # months (standard time) of the target; None: all


def _data(name):
    return resources.files("ny_load_model").joinpath("data", name)


def npcc_buses() -> pd.DataFrame:
    with _data("npcc_new.csv").open() as f:
        return pd.read_csv(f)


def baseline_participation() -> pd.DataFrame:
    """zone, bus_id, participation_factor (sums to 1 in each zone), sorted by zone and bus."""
    n = npcc_buses()
    load = n["sumLoadP0"].astype(float).copy()
    zero_zone = n.groupby("zoneID")["sumLoadP0"].transform("sum") == 0
    load[zero_zone] = 0.01
    share = load / load.groupby(n["zoneID"]).transform("sum")
    out = pd.DataFrame({"zone": n["zoneID"], "bus_id": n["busIdx"].astype(int), "participation_factor": share})
    out = out[out["participation_factor"] > 0].sort_values(["zone", "bus_id"]).reset_index(drop=True)
    return out


def county_buses() -> pd.DataFrame:
    """county, bus_id, zone, weight (the county's share going to the bus; sums to 1 for each county)."""
    with _data("county_buses.csv").open() as f:
        return pd.read_csv(f)


def county_increase(stock: str, upgrade: int = None) -> pd.DataFrame:
    """The shipped county table for one upgrade: county, annual_mwh, heating_mwh, winter_mwh."""
    upgrade = DEFAULT_UPGRADE[stock] if upgrade is None else int(upgrade)
    with _data("county_increase.csv").open() as f:
        t = pd.read_csv(f)
    t = t[(t["stock"] == stock) & (t["upgrade"] == upgrade)]
    if t.empty:
        raise KeyError(f"no county table for {stock} upgrade {upgrade}: add it with scripts/make_county_increase.py")
    return t.drop(columns=["stock", "upgrade"]).set_index("county")


def target_months(stock: str):
    return TARGET_MONTHS[stock]


def bus_target(stock: str, upgrade: int = None) -> pd.DataFrame:
    """zone, bus_id, mwh: the upgrade's added electricity over the target period, by bus."""
    target = county_increase(stock, upgrade)[TARGET_COLUMN[stock]]
    cb = county_buses()
    missing = sorted(set(target.index) - set(cb["county"]))
    if missing:
        raise ValueError(f"counties with no bus: {missing}")
    cb["mwh"] = cb["weight"] * cb["county"].map(target).fillna(0.0)
    return cb.groupby(["zone", "bus_id"], as_index=False)["mwh"].sum()


def zone_target(stock: str, upgrade: int = None) -> pd.Series:
    """The upgrade's added electricity over the target period (MWh in 2018) by zone."""
    z = bus_target(stock, upgrade).groupby("zone")["mwh"].sum().reindex(ZONES).fillna(0.0)
    if (z <= 0).any():
        raise ValueError(f"{stock} upgrade {upgrade}: no added load over the target period in zones "
                         f"{list(z[z <= 0].index)}")
    return z


def zone_shares(stock: str, upgrade: int = None) -> pd.Series:
    """Each zone's share of the upgrade's added electricity over the target period (sums to 1)."""
    z = zone_target(stock, upgrade)
    return z / z.sum()


def sector_participation(stock: str, upgrade: int = None) -> pd.DataFrame:
    """zone, bus_id, participation_factor for the residential (resstock) or commercial (comstock) component: each
    bus's share of its zone's target. Buses whose target is zero or negative are left out."""
    b = bus_target(stock, upgrade)
    b = b[b["mwh"] > 0].copy()
    b["participation_factor"] = b["mwh"] / b.groupby("zone")["mwh"].transform("sum")
    return b[["zone", "bus_id", "participation_factor"]].sort_values(["zone", "bus_id"]).reset_index(drop=True)
