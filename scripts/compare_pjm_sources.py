"""Compare PJM networks trained on PJM's Data Miner load and on FERC Form 714's public total (inside the lab only).

Trains three baseline networks for PJM's total load on the historical TGW temperature, each with one temperature, the
population-weighted mean over PJM's 20 transmission zones (`weather.region_temperature(..., "PJM")`), and day of
week and holidays in Eastern time:
- dm6: the sum of Data Miner's 20 zones, 2014-2019;
- dm5: the same sum, in FERC's training years, 2014 and 2016-2019;
- ferc: FERC Form 714's PJM total (`ferc714.prepare`), 2014 and 2016-2019.
dm5 against ferc shows the effect of the data, and dm6 against dm5 the effect of adding 2015. Each network's members,
one per seed, predict every hour of each TGW experiment with zone temperatures in <zone temperature dir>
(T2_zones_<experiment>.parquet, from scripts/hopper/extract_tgw_cells.sbatch), with the year input at 2019. The spread
between members shows how much the networks differ from seed to seed alone.

Writes to <out dir>:
- dm6.pkl, dm5.pkl, ferc.pkl: the networks;
- predictions_<experiment>.parquet: hourly load (MW), one column per network and member (dm6_s0, ...) and each
  network's mean (dm6, ...);
- annual.csv: for each experiment, year and column, the annual energy (TWh) and peak (GW), in full UTC years only;
- fit.csv: each network against both observed series, in the network's training years in which the observed series
  is usable (FERC's 2015 is not), with the year input at each hour's own year.
Data Miner's load and everything computed from it are for use inside the lab only (PJM's terms): put <out dir> under
data/, which git ignores, and keep its contents out of the repository and any archive.

Usage:
  python scripts/compare_pjm_sources.py <zone temperature dir> <Data Miner load> <FERC 714 load> <out dir> [--seeds N]
where <Data Miner load> is `ny-load-model download-pjm`'s output and <FERC 714 load> `download-ferc714`'s.
"""
import argparse
from pathlib import Path

import numpy as np
import pandas as pd

from ny_load_model import networks, pjm
from ny_load_model.baseline import BaselineModel, build_features
from ny_load_model.weather import region_temperature

EASTERN = "America/New_York"
HISTORICAL = "historical_1980_2019"
VALID_YEARS = {"dm": [2014, 2015, 2016, 2017, 2018, 2019], "ferc": [2014, 2016, 2017, 2018, 2019]}
RUNS = {"dm6": ("dm", [2014, 2015, 2016, 2017, 2018, 2019]),
        "dm5": ("dm", [2014, 2016, 2017, 2018, 2019]),
        "ferc": ("ferc", [2014, 2016, 2017, 2018, 2019])}


def read_temperatures(zone_dir) -> dict[str, pd.DataFrame]:
    out = {}
    for p in sorted(Path(zone_dir).glob("T2_zones_*.parquet")):
        zones = pd.read_parquet(p).astype(float)
        out[p.stem.removeprefix("T2_zones_")] = region_temperature(zones, "PJM").to_frame("PJM")
    if HISTORICAL not in out:
        raise SystemExit(f"no T2_zones_{HISTORICAL}.parquet in {zone_dir}")
    return out


def read_loads(dm_path, ferc_path) -> dict[str, pd.DataFrame]:
    dm = pd.read_parquet(dm_path)
    total = dm[pjm.ZONES].sum(axis=1, min_count=len(pjm.ZONES))      # hours with all 20 zones only
    return {"dm": total.to_frame("PJM"), "ferc": pd.read_parquet(ferc_path)[["PJM"]]}


def member_predictions(model: BaselineModel, temp: pd.DataFrame, year=None) -> np.ndarray:
    """One column per member (seed) of the network's ensemble."""
    X = build_features(temp, year=model.default_year if year is None else year, zones=model.zones,
                       timezone=model.timezone, holidays=model.holidays)
    Xs = model.ensemble.scaler.transform(X[model.ensemble.features].to_numpy(float))
    return np.column_stack([np.asarray(m.predict(Xs)).ravel() for m in model.ensemble.models])


def annual(pred: pd.DataFrame) -> pd.DataFrame:
    full = pred.groupby(pred.index.year).size()
    full = full[full >= 8760].index
    p = pred[pred.index.year.isin(full)]
    g = p.groupby(p.index.year)
    energy = (g.sum() / 1e6).stack().rename("twh")
    peak = (g.max() / 1e3).stack().rename("peak_gw")
    out = pd.concat([energy, peak], axis=1)
    out.index.names = ["year", "column"]
    return out.reset_index()


def main(argv=None):
    a = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    a.add_argument("zone_dir")
    a.add_argument("dm_load")
    a.add_argument("ferc_load")
    a.add_argument("out_dir")
    a.add_argument("--seeds", type=int, default=len(networks.SEEDS))
    args = a.parse_args(argv)
    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)

    temps = read_temperatures(args.zone_dir)
    loads = read_loads(args.dm_load, args.ferc_load)
    hist = temps[HISTORICAL]

    models, fit_rows = {}, []
    for name, (source, years) in RUNS.items():
        print(f"{name}: {source}, {years}", flush=True)
        m = BaselineModel.fit(loads[source], hist, years=years, seeds=range(args.seeds), zones=["PJM"],
                              timezone=EASTERN, holidays="US")
        m.save(out / f"{name}.pkl")
        models[name] = m
        fitted = pd.Series(member_predictions(m, hist, year="actual").mean(axis=1), index=hist.index)
        for obs_name, obs in loads.items():
            both = pd.concat([fitted.rename("pred"), obs["PJM"].rename("obs")], axis=1, sort=True).dropna()
            both = both[both.index.year.isin(set(years) & set(VALID_YEARS[obs_name]))]
            err = both["pred"] - both["obs"]
            fit_rows.append({"network": name, "observed": obs_name, "hours": len(both),
                             "bias_mw": err.mean(), "rmse_mw": np.sqrt((err ** 2).mean()),
                             "mape_pct": 100 * (err.abs() / both["obs"]).mean()})
    pd.DataFrame(fit_rows).to_csv(out / "fit.csv", index=False)

    rows = []
    for exp, temp in temps.items():
        cols = {}
        for name, m in models.items():
            p = member_predictions(m, temp)
            for k in range(p.shape[1]):
                cols[f"{name}_s{k}"] = p[:, k]
            cols[name] = p.mean(axis=1)
        pred = pd.DataFrame(cols, index=temp.index).astype("float32")
        pred.to_parquet(out / f"predictions_{exp}.parquet", compression="zstd")
        rows.append(annual(pred.astype(float)).assign(experiment=exp))
        print(f"{exp}: {len(pred):,} hours", flush=True)
    summary = pd.concat(rows, ignore_index=True)
    summary.to_csv(out / "annual.csv", index=False)

    means = summary[summary["column"].isin(list(RUNS))]
    table = means.pivot_table(index="experiment", columns="column", values=["twh", "peak_gw"], aggfunc="mean")
    print(table.round(1).to_string())
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
