"""NREL tables from the Python package, for the Julia port's parity check (compare_nrel.jl).

Usage, from the repository root:
    uv run python test/parity/write_nrel_python.py <NREL cache directory> <output directory>
The cache directory is the one given to scripts/make_county_increase.py, which fills it with NREL's annual results
for New York and the NYISO hourly aggregates of ResStock upgrade 1 and ComStock upgrades 31 and 32. The script writes
the hourly increase of each upgrade (read_increase) and its county table (county_increase).
"""
import sys
from pathlib import Path

from ny_load_model import buildings

cache, out = Path(sys.argv[1]), Path(sys.argv[2])
out.mkdir(parents=True, exist_ok=True)
for stock, upgrade in [("resstock", 1), ("comstock", 31), ("comstock", 32)]:
    paths = sorted((cache / stock / f"upgrade={upgrade}").glob("*.csv"))
    inc = buildings.read_increase(paths)
    inc.to_frame().reset_index().to_parquet(out / f"increase_{stock}_{upgrade}.parquet")
    annual = cache / stock / "annual"
    upgrade_file = next(annual / n for n in buildings.annual_names(upgrade) if (annual / n).exists())
    base = annual / buildings.annual_names(0)[0]
    t = buildings.county_increase(stock, upgrade_file, base if stock == "comstock" else None)
    t.reset_index().to_parquet(out / f"county_{stock}_{upgrade}.parquet")
    print(stock, upgrade, len(paths), "aggregates,", len(inc), "hours,", len(t), "counties")
