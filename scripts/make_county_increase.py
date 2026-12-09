"""Write src/ny_load_model/data/county_increase.csv: the electricity each upgrade adds in each New York county.

Usage: uv run python scripts/make_county_increase.py <cache dir> [stock:upgrade ...]

Downloads NREL's per-building annual results for New York to <cache dir> and sums the weighted increase by county
(buildings.county_increase); ComStock also needs its baseline file, whose monthly consumption gives the winter
increase. The upgrades default to ResStock upgrade 1 and ComStock upgrades 32 and 31, and the table is rewritten with
only the upgrades given. Prints each upgrade's New York totals next to those of the NYISO hourly aggregates the
networks are trained on, which should agree. Downloads about 260 MB of annual results, plus about 1.1 GB of hourly
aggregates for the comparison if they are not already in <cache dir>.
"""
import sys
from pathlib import Path

import pandas as pd

from ny_load_model import buildings

PACKAGES = [("resstock", 1), ("comstock", 32), ("comstock", 31)]
if len(sys.argv) > 2:
    PACKAGES = [(s, int(u)) for s, u in (a.split(":") for a in sys.argv[2:])]

cache = Path(sys.argv[1])
out = Path(__file__).resolve().parents[1] / "src/ny_load_model/data/county_increase.csv"
rows = []
for stock, up in PACKAGES:
    upgrade_file = buildings.download_annual(stock, up, cache)
    baseline_file = buildings.download_annual(stock, 0, cache) if stock == "comstock" else None
    c = buildings.county_increase(stock, upgrade_file, baseline_file)
    rows.append(c.reset_index().assign(stock=stock, upgrade=up))
    inc = buildings.read_increase(buildings.download_aggregates(stock, up, cache, verbose=False))
    winter = inc[(inc.index - pd.Timedelta(hours=buildings.STANDARD_OFFSET_HOURS)).month.isin([1, 2, 12])]
    files_winter = f"{c['winter_mwh'].sum() / 1e6:.3f}" if c["winter_mwh"].notna().all() else "none"
    print(f"{stock} upgrade {up}: annual {c['annual_mwh'].sum() / 1e6:.3f} TWh (aggregates {inc.sum() / 1e6:.3f}), "
          f"Jan, Feb and Dec {files_winter} TWh (aggregates {winter.sum() / 1e6:.3f}), "
          f"heating {c['heating_mwh'].sum() / 1e6:.3f} TWh")
table = pd.concat(rows, ignore_index=True)[["stock", "upgrade", "county", "annual_mwh", "heating_mwh", "winter_mwh"]]
table.to_csv(out, index=False, float_format="%.1f")
print(f"wrote {out}: {len(table)} rows")
