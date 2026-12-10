"""Write load in sienna_ny's formats.

sienna_ny (src/FULL_SIMULATION.jl) builds each bus's load as
    load_scaling[component] x participation_factor x zone series,
reading <TIMESERIES_DIR>/load_<name>_<year>.csv (a datetime column on the 2019 calendar, then one column per zone
in MW, 8,760 rows) and <RUN_DIR>/config/load/load_<name>_config.csv (it uses zone, bus_id and
participation_factor). The electrification level of the building series is either built into them, with
load_scaling 1.0 for them, or left to load_scaling, with the series written at full adoption (level 1).
"""
from pathlib import Path

import pandas as pd

from .timefeatures import ZONES, to_sienna_index

PREFIX = {"baseline": "base", "resstock": "res", "comstock": "com", "ev": "ev"}


def write_series(load: pd.DataFrame, name: str, year: int, out_dir) -> Path:
    """load: one standard year (8,760 UTC hours, 29 February removed) of MW by zone."""
    if name not in PREFIX:
        raise ValueError(f"unknown component {name!r}")
    df = to_sienna_index(load[ZONES])
    if df.isna().any().any():
        raise ValueError(f"load_{name}_{year}: missing values")
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"load_{name}_{year}.csv"
    df.to_csv(path, date_format="%Y-%m-%d %H:%M:%S")
    return path


def write_config(name: str, participation: pd.DataFrame, out_dir, zone_energy: pd.Series = None) -> Path:
    """participation: zone, bus_id, participation_factor. zone_energy (MWh by zone, optional) fills the
    informational columns total_zonal and load_MW / bus_load_MW (= participation_factor x total_zonal)."""
    p = participation.sort_values(["zone", "bus_id"]).reset_index(drop=True).copy()
    sums = p.groupby("zone")["participation_factor"].sum()
    if not ((sums - 1).abs() < 1e-9).all():
        raise ValueError(f"participation factors do not sum to 1 in zones {list(sums[(sums - 1).abs() >= 1e-9].index)}")
    total = (zone_energy if zone_energy is not None else pd.Series(dtype=float)).reindex(p["zone"]).to_numpy()
    load_col = "load_MW" if name == "baseline" else "bus_load_MW"
    out = pd.DataFrame({"zone": p["zone"], "bus_id": p["bus_id"].astype(int),
                        load_col: p["participation_factor"].to_numpy() * total, "total_zonal": total,
                        "participation_factor": p["participation_factor"],
                        "Name": [f"{PREFIX[name]}_{i:02d}" for i in range(len(p))]})
    d = Path(out_dir)
    d.mkdir(parents=True, exist_ok=True)
    path = d / f"load_{name}_config.csv"
    out.to_csv(path, index=False)
    return path
