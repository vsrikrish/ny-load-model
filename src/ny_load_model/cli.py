"""Command line: ny-load-model <command> --help for each command's options."""
import argparse
import sys
from pathlib import Path

import pandas as pd

from . import allocation, buildings, ferc714, ieso, isone, levels, nyiso, pjm
from .baseline import BaselineModel
from .build import build
from .buildings import SectorModel
from .timefeatures import SIENNA_YEAR, standard_hours
from .weather import read_neighbor_weights, read_zonal_temperature, zone_temperature


def years_arg(s: str) -> list[int]:
    """"1980-2019", "1983" or "1983,1999"."""
    out = []
    for part in s.split(","):
        a, _, b = part.partition("-")
        out += list(range(int(a), int(b or a) + 1))
    return out


def read_load(path) -> pd.DataFrame:
    df = pd.read_parquet(path) if str(path).endswith(".parquet") else pd.read_csv(path, index_col=0, parse_dates=True)
    df.index = pd.to_datetime(df.index)
    return df


def read_levels(value: str) -> pd.Series:
    """A number (statewide level) or a CSV with columns zone, level."""
    try:
        return levels.statewide(float(value))
    except ValueError:
        t = pd.read_csv(value)
        return t.set_index("zone")["level"]


def main(argv=None):
    p = argparse.ArgumentParser(prog="ny-load-model", description=__doc__)
    sub = p.add_subparsers(dest="command", required=True)

    a = sub.add_parser("download-nyiso", help="download NYISO palIntegrated zips and write hourly UTC zonal load")
    a.add_argument("--years", type=years_arg, required=True, help="e.g. 2002-2019")
    a.add_argument("--zip-dir", required=True)
    a.add_argument("--out", required=True, help="hourly load by zone, .parquet or .csv")

    a = sub.add_parser("download-isone", help="download ISO-NE SMD hourly workbooks and write hourly UTC zonal load "
                                              "(needs the neighbors extra)")
    a.add_argument("--years", type=years_arg, required=True, help="e.g. 2003-2019")
    a.add_argument("--raw-dir", required=True)
    a.add_argument("--out", required=True, help="hourly load by zone, .parquet or .csv")

    a = sub.add_parser("download-ieso", help="download IESO demand reports and write hourly UTC load")
    a.add_argument("--kind", choices=sorted(ieso.URLS), default="ontario",
                   help="ontario: Ontario Demand (from 2002); zonal: the ten zones (from 2003)")
    a.add_argument("--years", type=years_arg, required=True, help="e.g. 2002-2019")
    a.add_argument("--raw-dir", required=True)
    a.add_argument("--out", required=True, help="hourly load, .parquet or .csv")

    a = sub.add_parser("download-pjm", help="download PJM's metered load from Data Miner and write hourly UTC load "
                                            "by transmission zone (needs PJM_DATAMINER_KEY; PJM's terms allow "
                                            "internal use only)")
    a.add_argument("--years", type=years_arg, required=True, help="e.g. 2002-2019")
    a.add_argument("--raw-dir", required=True)
    a.add_argument("--out", required=True, help="hourly load by zone, .parquet or .csv")
    a.add_argument("--pause", type=float, default=10.0, help="seconds between requests to PJM (default 10)")

    a = sub.add_parser("neighbor-temperature", help="average a file of TGW cell temperatures "
                                                    "(scripts/hopper/extract_tgw_cells.py) into the temperature of "
                                                    "every zone in neighbor_weights.csv")
    a.add_argument("--cells", required=True, help="cell temperatures, .parquet")
    a.add_argument("--out", required=True, help="zone temperatures, .parquet")

    a = sub.add_parser("download-ferc714", help="download PUDL's FERC Form 714 hourly demand table and write PJM's "
                                                "hourly UTC total load (public data)")
    a.add_argument("--years", type=years_arg, required=True,
                   help="e.g. 2006-2019; the PJM network is to be trained on 2014 and 2016-2019")
    a.add_argument("--raw-dir", required=True)
    a.add_argument("--out", required=True, help="hourly load, .parquet or .csv")

    a = sub.add_parser("download-stock", help="download NREL NYISO aggregates for one upgrade")
    a.add_argument("--stock", choices=sorted(buildings.RELEASES), required=True)
    a.add_argument("--upgrade", type=int, help="default: resstock 1, comstock 32")
    a.add_argument("--cache-dir", required=True)

    a = sub.add_parser("train-baseline", help="train the baseline network")
    a.add_argument("--load", required=True, help="from download-nyiso")
    a.add_argument("--temperature", required=True, help="zonal temperature (acorn-julia's zonal_T2C_*.csv)")
    a.add_argument("--years", type=years_arg, help="training years (default: all with both)")
    a.add_argument("--seeds", type=int, default=3)
    a.add_argument("--out", required=True, help="model file (.pkl; a .json sidecar is written beside it)")

    a = sub.add_parser("train-buildings", help="train the residential or commercial network")
    a.add_argument("--stock", choices=sorted(buildings.RELEASES), required=True)
    a.add_argument("--upgrade", type=int)
    a.add_argument("--cache-dir", required=True, help="where download-stock put the aggregates")
    a.add_argument("--temperature", required=True, help="zonal temperature covering 2018")
    a.add_argument("--seeds", type=int, default=3)
    a.add_argument("--out", required=True)

    a = sub.add_parser("calibrate", help="electrification levels that meet target annual increments")
    a.add_argument("--model", required=True, help="a train-buildings model")
    a.add_argument("--temperature", required=True)
    a.add_argument("--year", type=int, required=True, help="weather year of the targets (EFS: 2012)")
    a.add_argument("--target-twh", required=True, help="statewide TWh, or a CSV with columns zone, twh")
    a.add_argument("--out", required=True, help="CSV of zone, level")

    a = sub.add_parser("build", help="write sienna_ny load series and configs for weather years")
    a.add_argument("--temperature", required=True)
    a.add_argument("--years", type=years_arg, required=True)
    a.add_argument("--series-dir", required=True, help="sienna_ny TIMESERIES_DIR")
    a.add_argument("--config-dir", help="sienna_ny <run>/config/load (configs are written only if given)")
    a.add_argument("--baseline-model")
    a.add_argument("--resstock-model")
    a.add_argument("--comstock-model")
    a.add_argument("--resstock-level", default="0", help="number or CSV of zone, level (default 0)")
    a.add_argument("--comstock-level", default="0")
    a.add_argument("--calendar-year", default=str(SIENNA_YEAR),
                   help=f"year whose days of week and holidays are used (default {SIENNA_YEAR}); 'own' for each "
                        "weather year's own")
    a.add_argument("--baseline-year", type=int, help="baseline network's year input (default: last training year)")

    args = p.parse_args(argv)
    if args.command in ("download-nyiso", "download-isone", "download-ieso", "download-pjm", "download-ferc714"):
        first, last = min(args.years), max(args.years)
        if args.command == "download-nyiso":
            nyiso.download(first, last, args.zip_dir)
            load = nyiso.prepare(args.zip_dir, first, last)
        elif args.command == "download-isone":
            isone.download(first, last, args.raw_dir)
            load = isone.prepare(args.raw_dir, first, last)
        elif args.command == "download-ieso":
            ieso.download(args.kind, first, last, args.raw_dir)
            load = ieso.prepare(args.raw_dir, first, last, args.kind)
        elif args.command == "download-ferc714":
            ferc714.download(args.raw_dir)
            load = ferc714.prepare(args.raw_dir, first, last)
        else:
            pjm.download(first, last, args.raw_dir, pause=args.pause)
            load = pjm.prepare(args.raw_dir, first, last)
        load.to_parquet(args.out) if args.out.endswith(".parquet") else load.to_csv(args.out)
        print(f"{args.out}: {len(load):,} hours; missing hours by zone: {load.isna().sum().to_dict()}")
    elif args.command == "neighbor-temperature":
        zones = zone_temperature(pd.read_parquet(args.cells), read_neighbor_weights()).astype("float32")
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        zones.to_parquet(args.out, compression="zstd")
        print(f"{args.out}: {len(zones):,} hours, {zones.shape[1]} zones")
    elif args.command == "download-stock":
        up = args.upgrade or buildings.DEFAULT_UPGRADE[args.stock]
        paths = buildings.download_aggregates(args.stock, up, args.cache_dir)
        print(f"{len(paths)} files in {paths[0].parent}")
    elif args.command == "train-baseline":
        m = BaselineModel.fit(read_load(args.load), read_zonal_temperature(args.temperature), years=args.years,
                              seeds=tuple(range(args.seeds)))
        m.save(args.out)
        print(f"wrote {args.out}")
    elif args.command == "train-buildings":
        up = args.upgrade or buildings.DEFAULT_UPGRADE[args.stock]
        paths = buildings.download_aggregates(args.stock, up, args.cache_dir)
        inc = buildings.read_increase(paths)
        m = SectorModel.fit(args.stock, up, inc, read_zonal_temperature(args.temperature),
                            allocation.zone_target(args.stock, up), allocation.target_months(args.stock),
                            seeds=tuple(range(args.seeds)))
        m.save(args.out)
        print(f"wrote {args.out}")
    elif args.command == "calibrate":
        m = SectorModel.load(args.model)
        full = m.predict(read_zonal_temperature(args.temperature), standard_hours(args.year))
        try:
            target = float(args.target_twh)
        except ValueError:
            target = pd.read_csv(args.target_twh).set_index("zone")["twh"]
        lev = levels.calibrate(full, target)
        lev.rename_axis("zone").reset_index().to_csv(args.out, index=False)
        print(lev.round(4).to_string())
    elif args.command == "build":
        sectors, sector_levels = {}, {}
        for name in ("resstock", "comstock"):
            path = getattr(args, f"{name}_model")
            if path:
                sectors[name] = SectorModel.load(path)
                sector_levels[name] = read_levels(getattr(args, f"{name}_level"))
        cal = None if args.calendar_year == "own" else int(args.calendar_year)
        summary = build(args.temperature, args.years, args.series_dir, args.config_dir,
                        baseline=BaselineModel.load(args.baseline_model) if args.baseline_model else None,
                        sectors=sectors, sector_levels=sector_levels, calendar_year=cal,
                        baseline_year=args.baseline_year)
        print(summary.groupby("component")[["twh", "peak_mw"]].describe().round(1).to_string())
    return 0


if __name__ == "__main__":
    sys.exit(main())
