"""The Python package's build output (load series and configs), for the Julia port's parity check (compare_build.jl).

Usage, from the repository root:
    uv run python test/parity/write_build_python.py <temperature> <model directory> <years> <output directory>
The model directory holds baseline.pkl (or baseline_airport.pkl), resstock_up01.pkl and comstock_up32.pkl, and
scripts/export_networks.py has written their .network.json files. Years are given as 1983 or 1983,1999. The build
uses residential level 0.5 and commercial level 0.25, and writes series to <output directory>/series and configs to
<output directory>/config. compare_build.jl runs the same build in Julia and compares the files.
"""
import sys
from pathlib import Path

from ny_load_model import levels
from ny_load_model.baseline import BaselineModel
from ny_load_model.build import build
from ny_load_model.buildings import SectorModel

temperature, model_dir, years, out = sys.argv[1], Path(sys.argv[2]), sys.argv[3], Path(sys.argv[4])
base = next(p for p in [model_dir / "baseline.pkl", model_dir / "baseline_airport.pkl"] if p.exists())
summary = build(temperature, [int(y) for y in years.split(",")], out / "series", out / "config",
                baseline=BaselineModel.load(base),
                sectors={"resstock": SectorModel.load(model_dir / "resstock_up01.pkl"),
                         "comstock": SectorModel.load(model_dir / "comstock_up32.pkl")},
                sector_levels={"resstock": levels.statewide(0.5), "comstock": levels.statewide(0.25)})
print(summary.to_string())
