"""Annual totals and peaks of the networks trained by train_tgw.sbatch, in every TGW weather year.

Usage: python scripts/hopper/check_tgw.py <models/tgw>

Reads temperature.parquet, baseline.pkl and the building models from the directory. For each complete weather year
after the first year of the record (which lacks a previous day; TGW's record also ends with one hour of the year after
its last), writes the statewide annual TWh and peak MW of each network to check.csv: the baseline with its year input
at the last training year, and each building network at full adoption, with its January, February and December TWh
and zone J's share. Prints 1983, 2018 and the range over the years, and each building network's 2018 totals against
NREL's (local standard time, as in training).
"""
import sys
from pathlib import Path

import pandas as pd

from ny_load_model.baseline import BaselineModel
from ny_load_model.buildings import SectorModel, target_hours
from ny_load_model.timefeatures import standard_hours

out = Path(sys.argv[1])
temp = pd.read_parquet(out / "temperature.parquet")
years = [y for y in sorted(set(temp.index.year))[1:] if standard_hours(y).isin(temp.index).all()]
models = {"baseline": BaselineModel.load(out / "baseline.pkl")}
models |= {p.stem: SectorModel.load(p) for p in sorted(out.glob("*stock_up*.pkl"))}

rows = []
for name, m in models.items():
    for y in years:
        load = m.predict(temp, standard_hours(y))
        total = load.sum(axis=1)
        winter = total[total.index.month.isin([1, 2, 12])]
        rows.append(dict(model=name, year=y, twh=total.sum() / 1e6, peak_mw=total.max(),
                         winter_twh=winter.sum() / 1e6, j_share=load["J"].sum() / total.sum()))
check = pd.DataFrame(rows)
check.to_csv(out / "check.csv", index=False, float_format="%.4f")

pd.set_option("display.width", 120)
for name, d in check.groupby("model", sort=False):
    d = d.set_index("year")
    print(f"\n{name}")
    print(d.reindex([1983, 2018]).round(3).to_string())
    print(d.drop(columns="model").agg(["min", "median", "max"]).round(3).to_string())
    m = models[name]
    if isinstance(m, SectorModel):
        months = m.info["target_months"]
        period = m.predict(temp, target_hours(months)).to_numpy().sum() / 1e6
        print(f"  2018, months {months or 'all'}: {period:.3f} TWh against NREL's county total "
              f"{m.info['target_twh']:.3f} (equal by construction)")
        print(f"  2018, whole year: {m.info['fitted_2018_twh']:.3f} TWh against NREL's aggregates "
              f"{m.info['train_twh']:.3f}")
