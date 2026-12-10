"""Tests of the PJM reader (pjm.py), against a fake Data Miner API."""
import numpy as np
import pandas as pd
import pytest

from ny_load_model import pjm


def rows(times, zone, area, mw):
    return [{"datetime_beginning_utc": t, "zone": zone, "load_area": area, "mw": m, "is_verified": True}
            for t, m in zip(times, mw)]


def fake_api(items, calls):
    """A stand-in for fetch_page that serves `items` page by page and records each request's parameters."""
    def fetch(params, key):
        calls.append(dict(params))
        start = params["startRow"]
        return {"items": items[start - 1:start - 1 + params["rowCount"]], "totalRows": len(items)}
    return fetch


def test_api_key_required(monkeypatch):
    monkeypatch.delenv(pjm.KEY_VARIABLE, raising=False)
    with pytest.raises(RuntimeError, match=pjm.KEY_VARIABLE):
        pjm.api_key()


def test_fetch_year_pages(monkeypatch):
    monkeypatch.setattr(pjm, "ROWS_PER_PAGE", 3)
    items = rows([f"2019-01-01T0{h}:00:00" for h in range(7)], "PS", "PS", range(7))
    calls = []
    df = pjm.fetch_year(2019, "k", pause=0, fetch=fake_api(items, calls), log=lambda m: None)
    assert len(df) == 7 and list(df.columns) == pjm.FIELDS
    assert [c["startRow"] for c in calls] == [1, 4, 7]
    assert calls[0]["datetime_beginning_utc"] == "2019-01-01 00:00 to 2019-12-31 23:59"


def test_fetch_year_checks_total(monkeypatch):
    def short(params, key):
        return {"items": [], "totalRows": 5}
    with pytest.raises(RuntimeError, match="got 0 rows"):
        pjm.fetch_year(2019, "k", pause=0, fetch=short, log=lambda m: None)


def test_download_and_prepare(tmp_path, monkeypatch):
    monkeypatch.setenv(pjm.KEY_VARIABLE, "k")
    hours = [f"2019-01-01T{h:02d}:00:00" for h in range(6)]
    items = (rows(hours, "PL", "PLCO", [100.0, 101, 102, 103, 104, 105])
             + rows(hours, "PL", "UGI", [10.0] * 6)                  # a second load area in the same zone
             + rows(hours[:1], "CNCT", "AE", [50.0])                 # an old zone label; AE is AECO's load area
             + rows(hours[1:2] + hours[4:], "AE", "AECO", [51.0, 54, 55])   # two hours missing
             + rows(hours, "EKPC", "EKPC", [0.0, 0, 0, 7, 7, 7])     # 0 MW until it starts
             + rows(hours, "RTO", "RTO", [999.0] * 6)                # PJM's total, not a zone
             + rows(hours, "OVEC", "OVEC", [60.0] * 6))              # left out
    calls = []
    paths = pjm.download(2019, 2019, tmp_path, pause=0, fetch=fake_api(items, calls), verbose=False)
    assert paths == [tmp_path / "hrl_load_metered_2019.csv"] and len(calls) == 1
    pjm.download(2019, 2019, tmp_path, pause=0, fetch=fake_api(items, calls), verbose=False)
    assert len(calls) == 1                                           # the file is not downloaded again

    load = pjm.prepare(tmp_path, 2019, 2019)
    assert list(load.columns) == ["AECO", "PPL", "EKPC"]             # in ZONES' order
    assert load.index[0] == pd.Timestamp("2019-01-01 00:00") and len(load) == 6
    np.testing.assert_allclose(load["PPL"], [110, 111, 112, 113, 114, 115])
    np.testing.assert_allclose(load["AECO"], [50, 51, 52, 53, 54, 55])     # gap interpolated
    assert load["EKPC"].iloc[:3].isna().all() and (load["EKPC"].iloc[3:] == 7).all()


def test_prepare_rejects_unknown_and_repeated_areas(tmp_path):
    hours = ["2019-01-01T00:00:00", "2019-01-01T01:00:00"]
    path = tmp_path / pjm.file_name(2019)
    pd.DataFrame(rows(hours, "XX", "NEWAREA", [1.0, 2.0]), columns=pjm.FIELDS).to_csv(path, index=False)
    with pytest.raises(ValueError, match="NEWAREA"):
        pjm.prepare(tmp_path, 2019, 2019)
    pd.DataFrame(rows(hours, "AE", "AECO", [1.0, 2.0]) + rows(hours[:1], "CNCT", "AECO", [1.0]),
                 columns=pjm.FIELDS).to_csv(path, index=False)
    with pytest.raises(ValueError, match="twice"):
        pjm.prepare(tmp_path, 2019, 2019)


def test_retry_seconds():
    assert pjm.retry_seconds("12", 0) == 12
    assert pjm.retry_seconds(None, 1) == 60
    assert pjm.retry_seconds("Wed, 21 Oct 2015 07:28:00 GMT", 0) == 30      # an HTTP date, not seconds
