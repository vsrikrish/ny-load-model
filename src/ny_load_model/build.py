"""From zonal temperature to sienna_ny's load files, one weather year at a time."""
from pathlib import Path

import pandas as pd

from . import allocation, levels as lv, sienna
from .baseline import BaselineModel
from .buildings import SectorModel
from .timefeatures import SIENNA_YEAR, standard_hours
from .weather import has_full_year, read_zonal_temperature


def build(temperature, years, series_dir, config_dir=None, baseline: BaselineModel = None,
          sectors: dict = None, sector_levels: dict = None, calendar_year=SIENNA_YEAR, baseline_year=None,
          var="T2C", verbose=True) -> pd.DataFrame:
    """Write load_<component>_<year>.csv for each weather year and, if config_dir is given, the configs.

    temperature: path to a zonal temperature file (weather.read_zonal_temperature) or a wide frame.
    sectors: {"resstock": SectorModel, "comstock": SectorModel}; sector_levels: {name: level Series by zone}.
    calendar_year: day of week and holidays come from this year (default 2019, sienna_ny's calendar); None uses
    each weather year's own calendar.
    baseline_year: the baseline network's year input (default: its last training year).
    Returns annual energy (TWh) and peak (MW) by year and component."""
    temp = temperature if isinstance(temperature, pd.DataFrame) else read_zonal_temperature(temperature, var)
    sectors = sectors or {}
    sector_levels = sector_levels or {}
    if baseline is None and not sectors:
        raise ValueError("no baseline or building model given: nothing to build")
    missing = set(sectors) - set(sector_levels)
    if missing:
        raise ValueError(f"no electrification level for {sorted(missing)}")
    rows, energy = [], {}
    for y in years:
        if not has_full_year(temp, y):
            raise ValueError(f"the temperature record does not cover all of {y}")
        times = standard_hours(y)
        out = {}
        if baseline is not None:
            out["baseline"] = baseline.predict(temp, times, year=baseline_year, calendar_year=calendar_year)
        for name, model in sectors.items():
            full = model.predict(temp, times, calendar_year=calendar_year)
            out[name] = lv.apply(full, sector_levels[name])
        for name, load in out.items():
            sienna.write_series(load, name, y, series_dir)
            energy.setdefault(name, []).append(load.sum())
            rows.append(dict(year=y, component=name, twh=load.to_numpy().sum() / 1e6,
                             peak_mw=load.sum(axis=1).max()))
        if verbose:
            print(f"{y}: " + ", ".join(f"{r['component']} {r['twh']:.1f} TWh" for r in rows[-len(out):]),
                  flush=True)
    if config_dir is not None:
        for name, e in energy.items():
            mean_energy = pd.concat(e, axis=1).mean(axis=1)
            part = (allocation.baseline_participation() if name == "baseline"
                    else allocation.sector_participation(name, sectors[name].upgrade))
            sienna.write_config(name, part, config_dir, zone_energy=mean_energy)
    summary = pd.DataFrame(rows)
    if len(summary):
        Path(series_dir).mkdir(parents=True, exist_ok=True)
        summary.to_csv(Path(series_dir) / "load_summary.csv", index=False)
    return summary
