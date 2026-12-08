from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from ny_load_model import allocation, levels, sienna
from ny_load_model.timefeatures import ZONES, standard_hours

DATA = Path(__file__).parent / "data"


def test_baseline_participation_reproduces_test_run():
    ours = allocation.baseline_participation()
    ref = pd.read_csv(DATA / "test_run_load_baseline_config.csv")
    assert list(ours["zone"]) == list(ref["zone"]) and list(ours["bus_id"]) == list(ref["bus_id"])
    assert np.allclose(ours["participation_factor"], ref["participation_factor"])


@pytest.mark.parametrize("stock", ["resstock", "comstock"])
def test_participation_sums_to_one_and_shares(stock):
    p = allocation.sector_participation(stock)
    assert np.allclose(p.groupby("zone")["participation_factor"].sum(), 1.0)
    s = allocation.zone_shares(stock)
    assert list(s.index) == ZONES and np.isclose(s.sum(), 1.0) and (s >= 0).all()


def test_baseline_participation_sums_to_one():
    p = allocation.baseline_participation()
    assert np.allclose(p.groupby("zone")["participation_factor"].sum(), 1.0)
    assert sorted(p["zone"].unique()) == ZONES


def full_adoption():
    t = standard_hours(2012)
    rng = np.random.default_rng(0)
    return pd.DataFrame(rng.uniform(0, 100, size=(len(t), len(ZONES))), index=t, columns=ZONES)


def test_calibrate_statewide_and_by_zone():
    f = full_adoption()
    lev = levels.calibrate(f, 0.5)
    assert np.isclose(levels.apply(f, lev).to_numpy().sum() / 1e6, 0.5)
    assert lev.nunique() == 1
    target = pd.Series({"A": 0.1, "J": 0.3})
    lev = levels.calibrate(f, target)
    e = levels.apply(f, lev).sum() / 1e6
    assert np.isclose(e["A"], 0.1) and np.isclose(e["J"], 0.3) and e.drop(["A", "J"]).eq(0).all()


def test_write_series_format(tmp_path):
    f = full_adoption()
    f.index = standard_hours(1983)
    path = sienna.write_series(f, "resstock", 1983, tmp_path)
    assert path.name == "load_resstock_1983.csv"
    back = pd.read_csv(path)
    assert list(back.columns) == ["datetime"] + ZONES and len(back) == 8760
    assert back["datetime"].iloc[0] == "2019-01-01 00:00:00" and back["datetime"].iloc[-1] == "2019-12-31 23:00:00"
    assert np.allclose(back[ZONES].to_numpy(), f.to_numpy())


def test_write_config_format(tmp_path):
    p = allocation.baseline_participation()
    energy = pd.Series(1.0e6, index=ZONES)
    path = sienna.write_config("baseline", p, tmp_path, zone_energy=energy)
    c = pd.read_csv(path)
    assert list(c.columns) == ["zone", "bus_id", "load_MW", "total_zonal", "participation_factor", "Name"]
    assert c["Name"].iloc[0] == "base_00" and np.allclose(c["load_MW"], c["participation_factor"] * 1.0e6)
    p2 = p.copy()
    p2.loc[0, "participation_factor"] = 0.5
    with pytest.raises(ValueError):
        sienna.write_config("baseline", p2, tmp_path)
    c = pd.read_csv(sienna.write_config("comstock", allocation.sector_participation("comstock"), tmp_path))
    assert "bus_load_MW" in c.columns and c["Name"].iloc[0] == "com_00"
