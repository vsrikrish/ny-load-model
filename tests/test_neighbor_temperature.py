"""Tests of the TGW cell extraction (scripts/hopper/extract_tgw_cells.py), on small synthetic files laid out like
TGW's WRF output, and of the city-to-cell matching (scripts/make_neighbor_cities.py)."""
import importlib.util
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

netCDF4 = pytest.importorskip("netCDF4")
ROOT = Path(__file__).resolve().parents[1]


def load_script(rel):
    spec = importlib.util.spec_from_file_location(Path(rel).stem, ROOT / rel)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


extract = load_script("scripts/hopper/extract_tgw_cells.py")
cities = load_script("scripts/make_neighbor_cities.py")

NY, NX = 6, 8


def kelvin(t_hours, y, x):
    """Known T2 in K: depends on hour, row and column."""
    return 273.15 + 0.5 * t_hours + 10 * y + x


def write_wrf(path, start, hours, units="K", fill_at=None):
    times = pd.date_range(start, periods=hours, freq="h")
    t0 = pd.Timestamp("2000-01-01 01:00")
    with netCDF4.Dataset(path, "w") as nc:
        nc.createDimension("Time", None)
        nc.createDimension("DateStrLen", 19)
        nc.createDimension("south_north", NY)
        nc.createDimension("west_east", NX)
        tv = nc.createVariable("Times", "S1", ("Time", "DateStrLen"))
        tv[:] = netCDF4.stringtochar(np.array([t.strftime("%Y-%m-%d_%H:%M:%S") for t in times], dtype="S19"))
        t2 = nc.createVariable("T2", "f4", ("Time", "south_north", "west_east"), fill_value=9.96921e36)
        if units is not None:
            t2.units = units
        h = ((times - t0) / pd.Timedelta("1h")).to_numpy()[:, None, None]
        yy, xx = np.meshgrid(np.arange(NY), np.arange(NX), indexing="ij")
        values = kelvin(h, yy[None], xx[None])
        if fill_at is not None:
            values = np.ma.masked_array(values, mask=np.zeros(values.shape, bool))
            values.mask[fill_at] = True                 # written as T2's fill value
        t2[:] = values


@pytest.fixture
def tgw(tmp_path):
    folder = tmp_path / "historical_2000_2000" / "hourly"
    folder.mkdir(parents=True)
    # two "weekly" files that share the 05:00 hour, the later one written first
    write_wrf(folder / "tgw_wrf_historical_hourly_2000-01-01_05_00_00.nc", "2000-01-01 05:00", 4)
    write_wrf(folder / "tgw_wrf_historical_hourly_2000-01-01_01_00_00.nc", "2000-01-01 01:00", 5)
    pd.DataFrame({"x": [2, 7, 2, 4], "y": [1, 5, 1, 6]}).to_csv(tmp_path / "cities.csv", index=False)
    return tmp_path


def test_extract_values_order_and_duplicates(tgw):
    out = tgw / "out" / "t2.parquet"
    extract.main([str(tgw), "historical_2000_2000", str(tgw / "cities.csv"), str(out)])
    df = pd.read_parquet(out)
    assert list(df.columns) == ["x2_y1", "x7_y5", "x4_y6"]          # distinct cells, sorted by y then x
    assert df.index.is_monotonic_increasing and not df.index.duplicated().any()
    assert len(df) == 8                                              # 01:00-08:00, the shared 05:00 once
    h = ((df.index - pd.Timestamp("2000-01-01 01:00")) / pd.Timedelta("1h")).to_numpy()
    for col, (x, y) in {"x2_y1": (2, 1), "x7_y5": (7, 5), "x4_y6": (4, 6)}.items():
        expected = kelvin(h, y - 1, x - 1) - 273.15                  # 1-based indices in the table
        np.testing.assert_allclose(df[col].to_numpy(), expected, atol=1e-3)
    assert df.dtypes.eq("float32").all()


@pytest.mark.parametrize("units", ["C", None])
def test_extract_rejects_other_or_missing_units(tgw, tmp_path, units):
    folder = tmp_path / "other" / "hourly"
    folder.mkdir(parents=True)
    write_wrf(folder / "tgw_wrf_x_hourly_2000-01-01_01_00_00.nc", "2000-01-01 01:00", 3, units=units)
    with pytest.raises(ValueError, match="expected 'K'"):
        extract.main([str(tmp_path), "other", str(tgw / "cities.csv"), str(tmp_path / "o.parquet")])


def test_extract_stops_on_fill_values(tgw, tmp_path):
    folder = tmp_path / "filled" / "hourly"
    folder.mkdir(parents=True)
    write_wrf(folder / "tgw_wrf_x_hourly_2000-01-01_01_00_00.nc", "2000-01-01 01:00", 3, fill_at=(1, 0, 1))
    with pytest.raises(ValueError, match="missing values"):     # cell x2_y1 at the second hour
        extract.main([str(tmp_path), "filled", str(tgw / "cities.csv"), str(tmp_path / "o.parquet")])


def test_extract_max_files(tgw):
    out = tgw / "first.parquet"
    extract.main([str(tgw), "historical_2000_2000", str(tgw / "cities.csv"), str(out), "--max-files", "1"])
    assert len(pd.read_parquet(out)) == 5                            # only the file starting at 01:00


def test_nearest_cells():
    grid = pd.DataFrame({"x": [1, 2, 1, 2], "y": [1, 1, 2, 2],
                         "lat": [40.0, 40.0, 40.1, 40.1], "lon": [-75.0, -74.9, -75.0, -74.9]})
    idx, dist = cities.nearest_cells(np.array([40.09, 40.01]), np.array([-74.91, -74.99]), grid)
    assert list(grid.loc[idx, "x"]) == [2, 1] and list(grid.loc[idx, "y"]) == [2, 1]
    assert (dist < 1.5).all()                                        # about 1.4 km at 40 N


def test_neighbor_cities_filters_areas():
    g = pd.DataFrame({"geonameid": [1, 2, 3, 4], "asciiname": ["Boston", "Toronto", "Quebec", "Denver"],
                      "lat": [42.36, 43.70, 46.81, 39.74], "lon": [-71.06, -79.42, -71.21, -104.98],
                      "fclass": ["P"] * 4, "fcode": ["PPLA2", "PPLA", "PPLA", "PPLA"],
                      "country": ["US", "CA", "CA", "US"],
                      "admin1": ["MA", "08", "10", "CO"], "admin2": ["025", "", "", "031"],
                      "population": [650000, 2700000, 530000, 700000]})
    grid = pd.DataFrame({"x": [1, 2], "y": [1, 1], "lat": [42.4, 43.7], "lon": [-71.0, -79.4]})
    out = cities.neighbor_cities(g, grid)
    assert list(out["name"]) == ["Boston", "Toronto"]
    assert list(out["area"]) == ["New England", "Ontario"]
    assert list(out["x"]) == [1, 2]
