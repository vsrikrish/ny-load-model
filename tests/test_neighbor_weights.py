"""Tests of the neighbors' population weights (scripts/make_neighbor_weights.py) and zone temperatures
(weather.zone_temperature)."""
import importlib.util
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from ny_load_model import isone, weather

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("make_neighbor_weights", ROOT / "scripts/make_neighbor_weights.py")
mnw = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mnw)


def counties():
    """A few counties as read_counties returns them; population 1000, 2000, ... in row order."""
    rows = [("51059", "Fairfax", "VA", False), ("51600", "Fairfax", "VA", True),
            ("51036", "Charles City", "VA", False), ("24033", "Prince George's", "MD", False),
            ("25021", "Norfolk", "MA", False), ("25005", "Bristol", "MA", False), ("44001", "Bristol", "RI", False),
            ("23005", "Cumberland", "ME", False)]
    unit, name, state, city = zip(*rows)
    return pd.DataFrame({"unit": unit, "name": name, "state": state,
                         "population": [1000 * (i + 1) for i in range(len(rows))], "lat": 40.0, "lon": -75.0,
                         "city": city})


def test_nearest_cells():
    grid = pd.DataFrame({"x": [1, 2, 1, 2], "y": [1, 1, 2, 2],
                         "lat": [40.0, 40.0, 40.1, 40.1], "lon": [-75.0, -74.9, -75.0, -74.9]})
    idx, dist = mnw.nearest_cells(np.array([40.09, 40.01]), np.array([-74.91, -74.99]), grid)
    assert list(grid.loc[idx, "x"]) == [2, 1] and list(grid.loc[idx, "y"]) == [2, 1]
    assert (dist < 1.5).all()                                        # about 1.4 km at 40 N


def test_match_county():
    c = counties()
    assert mnw.match_county(c, "VA", "Fairfax") == "51059"
    assert mnw.match_county(c, "VA", "Fairfax City") == "51600"     # the independent city
    assert mnw.match_county(c, "VA", "Charles City") == "51036"     # a county whose name ends in City
    assert mnw.match_county(c, "MD", "Prince Georges") == "24033"
    assert mnw.match_county(c, "VA", "Nowhere") is None


def test_new_england_zones():
    ne = mnw.new_england(counties()).set_index("unit")
    assert ne.loc["25021", "zone"] == "NEMA" and ne.loc["25005", "zone"] == "SEMA"
    assert ne.loc["44001", "zone"] == "RI" and ne.loc["23005", "zone"] == "ME"
    assert (ne["genx_zone"] == "NENG_Rest").all() and (ne["weight"] == ne["population"]).all()
    assert "51059" not in ne.index


def test_pjm_splits_shared_counties(monkeypatch):
    monkeypatch.setattr(mnw, "UTILITIES", {"A": ("PJM_East", [1]), "B": ("PJM_Rest", [2])})
    territory = pd.DataFrame({"Utility Number": [1, 1, 2], "State": ["VA", "VA", "VA"],
                              "County": ["Fairfax", "Fairfax City", "Fairfax"]})
    z = mnw.pjm(counties(), territory)
    weight = z.set_index(["zone", "unit"])["weight"]
    assert weight[("A", "51059")] == 500 and weight[("B", "51059")] == 500    # Fairfax County, in both zones
    assert weight[("A", "51600")] == 2000
    with pytest.raises(ValueError, match="Nowhere"):
        mnw.pjm(counties(), territory.assign(County=["Fairfax", "Nowhere", "Fairfax"]))
    with pytest.raises(ValueError, match="serve no county"):
        mnw.pjm(counties(), territory[territory["Utility Number"] == 1])


def test_ontario_drops_parts_of_cities():
    names = ["Toronto", "Etobicoke", "Annex", "Mississauga", "Thornhill", "Markham", "Ottawa", "Kanata", "Montreal"]
    g = pd.DataFrame({"geonameid": range(1, 10), "asciiname": names, "fclass": "P",
                      "fcode": ["PPLA", "PPL", "PPLX", "PPL", "PPL", "PPL", "PPLC", "PPL", "PPL"], "country": "CA",
                      "admin1": ["08"] * 8 + ["10"],
                      "admin2": ["", "3520", "3520", "3521", "3519", "3519", "3506", "3506", ""],
                      "admin3": ["", "3520005", "", "2105", "1936", "1936", "3506008", "3506008", ""],
                      "population": [2794356, 365000, 30526, 717961, 115292, 338503, 1017449, 90000, 1600000],
                      "lat": 43.7, "lon": -79.4})
    on = mnw.ontario(g)
    assert sorted(on["name"]) == ["Markham", "Mississauga", "Ottawa", "Toronto"]
    assert (on["zone"] == "ON").all() and (on["genx_zone"] == "IESO").all()


def test_zone_temperature():
    cells = pd.DataFrame({"x1_y1": [0.0, 1, 2], "x2_y1": [10.0, 11, 12], "x3_y1": [5.0, 5, 5]},
                         index=pd.date_range("2000-01-01", periods=3, freq="h"))
    w = pd.DataFrame({"zone": ["A", "A", "A", "B"], "x": [1, 2, 2, 3], "y": [1, 1, 1, 1],
                      "weight": [1.0, 2.0, 1.0, 7.0]})
    t = weather.zone_temperature(cells, w)
    assert list(t.columns) == ["A", "B"]
    np.testing.assert_allclose(t["A"], [7.5, 8.5, 9.5])            # (1 * x1 + 3 * x2) / 4
    np.testing.assert_allclose(t["B"], 5.0)
    with pytest.raises(ValueError, match="x9_y9"):
        weather.zone_temperature(cells, pd.DataFrame({"zone": ["C"], "x": [9], "y": [9], "weight": [1.0]}))


def test_packaged_weights():
    w = weather.read_neighbor_weights()
    assert w.groupby("genx_zone")["zone"].nunique().to_dict() == {"IESO": 1, "NENG_Rest": 8, "PJM_East": 8,
                                                                  "PJM_Rest": 12}
    assert (w["weight"] > 0).all() and w["cell_km"].max() < 10
    assert set(weather.read_neighbor_weights("NENG_Rest")["zone"]) == set(isone.ZONES)
    with pytest.raises(ValueError, match="unknown GenX zone"):
        weather.read_neighbor_weights("HQ")
