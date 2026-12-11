import numpy as np
import pandas as pd
import pytest

from ny_load_model import cli, weather


def random_cells(seed=0, hours=5):
    w = weather.read_neighbor_weights()
    cells = sorted(set("x" + w["x"].astype(str) + "_y" + w["y"].astype(str)))
    rng = np.random.default_rng(seed)
    index = pd.date_range("2000-01-01", periods=hours, freq="h", name="time")
    return pd.DataFrame(rng.normal(10, 8, (hours, len(cells))), index=index, columns=cells)


def test_region_temperature_equals_pooled_weights():
    cells = random_cells()
    zones = weather.zone_temperature(cells, weather.read_neighbor_weights())
    pooled = weather.zone_temperature(cells, weather.read_neighbor_weights("PJM"))["PJM"]
    assert weather.region_temperature(zones, "PJM").to_numpy() == pytest.approx(pooled.to_numpy())
    ieso = weather.zone_temperature(cells, weather.read_neighbor_weights("IESO"))
    assert weather.region_temperature(zones, "IESO").to_numpy() == pytest.approx(ieso.iloc[:, 0].to_numpy())


def test_region_temperature_needs_its_zones():
    zones = pd.DataFrame({"AECO": [1.0]})
    with pytest.raises(ValueError, match="no temperature"):
        weather.region_temperature(zones, "PJM")
    with pytest.raises(ValueError, match="unknown"):
        weather.region_temperature(zones, "XX")


def test_neighbor_temperature_command(tmp_path):
    cells = random_cells(hours=3)
    cells.to_parquet(tmp_path / "cells.parquet")
    cli.main(["neighbor-temperature", "--cells", str(tmp_path / "cells.parquet"),
              "--out", str(tmp_path / "zones" / "zones.parquet")])
    zones = pd.read_parquet(tmp_path / "zones" / "zones.parquet")
    assert zones.shape == (3, weather.read_neighbor_weights()["zone"].nunique())
    assert (zones.dtypes == "float32").all()
    assert zones.index.equals(cells.index)
