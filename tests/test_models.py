"""Fit the networks on small synthetic data: shapes, the fixed-year input, zone shares and save/load."""
import numpy as np
import pandas as pd
import pytest

from ny_load_model import buildings
from ny_load_model.baseline import BaselineModel, build_features
from ny_load_model.buildings import SectorModel
from ny_load_model.timefeatures import ZONES, standard_hours


def synthetic(years=(2014, 2015)):
    t = pd.date_range(f"{years[0]}-01-01", f"{years[-1]}-12-31 23:00", freq="h")
    rng = np.random.default_rng(1)
    season = 10 - 12 * np.cos(2 * np.pi * (t.day_of_year.to_numpy() - 15) / 365)
    temp = pd.DataFrame({z: season + 2 * np.sin(2 * np.pi * t.hour.to_numpy() / 24) + rng.normal(0, 1, len(t))
                         for z in ZONES}, index=t)
    load = pd.DataFrame({z: 1000 + 20 * (temp[z] - 18).abs() + 50 * (t.year.to_numpy() - years[0])
                         for z in ZONES}, index=t)
    return load, temp


@pytest.fixture(scope="module")
def baseline_model():
    load, temp = synthetic()
    return BaselineModel.fit(load, temp, seeds=(0,), verbose=False), load, temp


def test_baseline_shapes_and_years(baseline_model):
    m, load, temp = baseline_model
    assert m.train_years == [2014, 2015] and m.default_year == 2015
    p = m.predict(temp, standard_hours(2015))
    assert p.shape == (8760, 11) and list(p.columns) == ZONES and not p.isna().any().any()


def test_baseline_fixed_year(baseline_model):
    m, load, temp = baseline_model
    times = standard_hours(2014)
    X_fixed = build_features(temp, times, year=m.default_year)
    X_own = build_features(temp, times, year="actual")
    assert (X_fixed["year"] == 2015).all() and (X_own["year"] == 2014).all()
    fixed = m.predict(temp, times)                     # default: the last training year
    own = m.predict(temp, times, year="actual")
    assert not np.allclose(fixed.to_numpy(), own.to_numpy())
    assert np.allclose(fixed.to_numpy(), m.predict(temp, times, year=2015).to_numpy())


def test_baseline_save_load(baseline_model, tmp_path):
    m, load, temp = baseline_model
    m.save(tmp_path / "baseline.pkl")
    assert (tmp_path / "baseline.json").exists()
    m2 = BaselineModel.load(tmp_path / "baseline.pkl")
    times = standard_hours(2015)[:48]
    assert np.allclose(m.predict(temp, times).to_numpy(), m2.predict(temp, times).to_numpy())


def test_read_increase_hours_and_sign(tmp_path):
    stamps = pd.date_range("2018-01-01 00:15", "2018-01-01 03:00", freq="15min")
    df = pd.DataFrame({"timestamp": stamps.strftime("%Y-%m-%d %H:%M:%S"),
                       buildings.SAVINGS: -250.0})          # -250 kWh per 15 min = +1 MW over an hour
    p = tmp_path / "up01-nyiso-x.csv"
    df.to_csv(p, index=False)
    inc = buildings.read_increase([p, p])
    # steps ending 00:15-01:00 EST form the hour starting 00:00 EST = 05:00 UTC
    assert list(inc.index) == list(pd.date_range("2018-01-01 05:00", periods=3, freq="h"))
    assert np.allclose(inc.to_numpy(), 2.0)


def test_sector_model_zone_shares():
    _, temp = synthetic((2018,))
    t = temp.index
    inc = pd.Series(500 + 30 * (18 - temp.mean(axis=1)).clip(lower=0), index=t)
    shares = pd.Series(np.linspace(1, 2, 11), index=ZONES)
    m = SectorModel.fit("resstock", 1, inc, temp, shares, seeds=(0,), verbose=False)
    assert np.isclose(m.zone_shares.sum(), 1.0)
    p = m.predict(temp, standard_hours(2018))
    assert p.shape == (8760, 11)
    same = temp.copy()
    same[:] = temp.mean(axis=1).to_numpy()[:, None]      # identical weather in every zone
    q = m.predict(same, standard_hours(2018))
    assert np.allclose(q.div(m.zone_shares, axis=1).std(axis=1), 0.0)   # zones differ only by their share


def test_aggregate_names_try_both_paddings():
    assert buildings.aggregate_names(1, "warehouse") == ["up01-nyiso-warehouse.csv", "up1-nyiso-warehouse.csv"]
    assert buildings.aggregate_names(32, "warehouse")[0] == "up32-nyiso-warehouse.csv"


def test_build_writes_sienna_files(baseline_model, tmp_path):
    from ny_load_model import levels
    from ny_load_model.build import build
    m, load, temp = baseline_model
    _, temp18 = synthetic((2018,))
    inc = pd.Series(500 + 30 * (18 - temp18.mean(axis=1)).clip(lower=0), index=temp18.index)
    sec = SectorModel.fit("resstock", 1, inc, temp18, pd.Series(1.0, index=ZONES), seeds=(0,), verbose=False)
    summary = build(temp, [2015], tmp_path / "ts", tmp_path / "cfg", baseline=m, sectors={"resstock": sec},
                    sector_levels={"resstock": levels.statewide(0.5)}, verbose=False)
    assert set(summary["component"]) == {"baseline", "resstock"}
    for name in ("baseline", "resstock"):
        s = pd.read_csv(tmp_path / "ts" / f"load_{name}_2015.csv")
        assert len(s) == 8760 and list(s.columns) == ["datetime"] + ZONES
        c = pd.read_csv(tmp_path / "cfg" / f"load_{name}_config.csv")
        assert np.allclose(c.groupby("zone")["participation_factor"].sum(), 1.0)
    full = sec.predict(temp, standard_hours(2015), calendar_year=2019)      # build's default calendar
    s = pd.read_csv(tmp_path / "ts" / "load_resstock_2015.csv")
    assert np.allclose(s[ZONES].to_numpy(), 0.5 * full.to_numpy())
    with pytest.raises(ValueError):
        build(temp, [2016], tmp_path / "ts", verbose=False, baseline=m)      # no temperature for 2016
