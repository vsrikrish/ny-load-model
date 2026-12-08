"""Where each component's load goes: zone shares and each bus's share of its zone (participation factors).

- Baseline: acorn-julia's `baseline_load_to_bus` (src/python/load_model_multizone.py): each bus takes its zone's load
  in proportion to its load in NPCC's 2019 network (npcc_new.csv, sumLoadP0); in a zone whose buses all have zero
  load, every bus gets 0.01, i.e. an equal share. Buses with a zero share are left out.
- Residential and commercial: the participation factors and zone totals of sienna_ny's runs/test_run configs,
  which come from acorn-julia's `assign_loads_to_bus` (county weights from NREL sample counts; each county's load
  split evenly over the buses in it, or given to the nearest bus). A zone's share of the sector is its total over
  all zones.

See data/PROVENANCE.md for where each file comes from.
"""
from importlib import resources

import pandas as pd

from .timefeatures import ZONES

SECTOR_FILES = {"resstock": "load_resstock_config.csv", "comstock": "load_comstock_config.csv"}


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


def sector_config(stock: str) -> pd.DataFrame:
    with _data(SECTOR_FILES[stock]).open() as f:
        return pd.read_csv(f)


def sector_participation(stock: str) -> pd.DataFrame:
    """zone, bus_id, participation_factor for the residential (resstock) or commercial (comstock) component."""
    c = sector_config(stock)
    return c[["zone", "bus_id", "participation_factor"]].sort_values(["zone", "bus_id"]).reset_index(drop=True)


def zone_shares(stock: str) -> pd.Series:
    """Each zone's share of the sector's load (sums to 1)."""
    c = sector_config(stock)
    total = c.groupby("zone")["total_zonal"].first().reindex(ZONES).fillna(0.0)
    return total / total.sum()
