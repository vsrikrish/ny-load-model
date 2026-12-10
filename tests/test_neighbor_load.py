"""ISO-NE and IESO load readers on small synthetic files laid out like the published ones."""
import numpy as np
import pandas as pd
import pytest

from ny_load_model import ieso, isone


def isone_days(days):
    """Rows for each day: 24 hours ending 1-24, load = 1000 + 10 * hour ending."""
    rows = []
    for d in days:
        for h in range(1, 25):
            rows.append({"Date": pd.Timestamp(d), "Hour": h, "DA_DEMD": 1.0, "DEMAND": 1000.0 + 10 * h})
    return pd.DataFrame(rows)


def write_isone(path, days, old_names=True, drop_zone=None):
    pytest.importorskip("openpyxl")
    df = isone_days(days)
    zones = ["ME", "NH", "VT", "CT", "RI"] + (["SEMASS", "WCMASS", "NEMASSBOST"] if old_names
                                               else ["SEMA", "WCMA", "NEMA"])
    with pd.ExcelWriter(path) as w:
        pd.DataFrame({"note": ["synthetic"]}).to_excel(w, sheet_name="Notes", index=False)
        df.assign(DEMAND=df["DEMAND"] * 8).to_excel(w, sheet_name="ISONE CA", index=False)
        for z in zones:
            if z != drop_zone:
                df.to_excel(w, sheet_name=z, index=False)
        pd.DataFrame({"check": [1]}).to_excel(w, sheet_name="Verification", index=False)


def test_isone_to_utc_dst_days():
    rows = [dict(date=pd.Timestamp(d), hour_ending=h, zone="ME", load=1.0)
            for d in ["2019-03-10", "2019-11-03", "2019-07-01"] for h in range(1, 25)]
    out = isone.to_utc(pd.DataFrame(rows))
    t = {(r.date.strftime("%m-%d"), r.hour_ending): r.time for r in out.itertuples()}
    assert ("03-10", 2) not in t and ("11-03", 2) not in t        # hour ending 2 dropped on both DST days
    assert t[("03-10", 1)] == pd.Timestamp("2019-03-10 05:00")    # began 00:00 EST
    assert t[("03-10", 3)] == pd.Timestamp("2019-03-10 06:00")    # ended 03:00 EDT, began 01:00 EST
    assert t[("03-10", 24)] == pd.Timestamp("2019-03-11 03:00")   # began 23:00 EDT
    assert t[("11-03", 1)] == pd.Timestamp("2019-11-03 04:00")    # began 00:00 EDT
    assert t[("11-03", 3)] == pd.Timestamp("2019-11-03 07:00")    # began 02:00 EST, after the repeated hour
    assert t[("07-01", 1)] == pd.Timestamp("2019-07-01 04:00")
    sizes = out.groupby(out["date"].dt.strftime("%m-%d")).size()
    assert sizes.to_dict() == {"03-10": 23, "07-01": 24, "11-03": 23}


def test_isone_prepare(tmp_path):
    days = pd.date_range("2007-11-03", "2007-11-05", freq="D")      # 4 November 2007 is the fall DST day
    write_isone(tmp_path / isone.file_name(2007), days)
    load = isone.prepare(tmp_path, 2007, 2007)
    assert list(load.columns) == isone.ZONES                        # old sheet names mapped; system sheet ignored
    assert load.index[0] == pd.Timestamp("2007-11-03 04:00") and load.index.is_monotonic_increasing
    assert len(load) == 24 + 25 + 24 and not load.isna().any().any()
    # the two hours the merged hour ending 2 stood for are interpolated between hour endings 1 and 3
    me = load["ME"]
    assert me[pd.Timestamp("2007-11-04 04:00")] == 1010 and me[pd.Timestamp("2007-11-04 07:00")] == 1030
    assert np.isclose(me[pd.Timestamp("2007-11-04 05:00")], 1010 + 20 / 3)
    assert me[pd.Timestamp("2007-11-03 04:00")] == 1010 and me[pd.Timestamp("2007-11-05 05:00")] == 1010


def test_isone_missing_zone(tmp_path):
    write_isone(tmp_path / isone.file_name(2007), ["2007-07-01"], old_names=False, drop_zone="RI")
    with pytest.raises(ValueError, match="RI"):
        isone.read_year(tmp_path / isone.file_name(2007))


def test_isone_file_names_and_years():
    assert isone.file_name(2015) == "2015_smd_hourly.xls" and isone.file_name(2019) == "2019_smd_hourly.xlsx"
    with pytest.raises(ValueError, match="2020"):
        isone.download(2019, 2020, "/nonexistent")


def write_ieso(path, kind, days, zero_hour=None):
    lines = ["\\\\Hourly Demand Report,,,", "\\\\Created at 2020-01-31 08:00:00,,,", "\\\\For 2019,,,"]
    if kind == "ontario":
        lines.append("Date,Hour,Market Demand,Ontario Demand")
    else:
        lines.append("Date,Hour,Ontario Demand," + ",".join(ieso.ZONES) + ",Zone Total,Diff")
    for d in days:
        for h in range(1, 25):
            if kind == "ontario":
                lines.append(f"{d},{h},{15000 + h},{14000 + h}")
            else:
                z = [0] * 10 if (d, h) == zero_hour else [1000 + h + k for k in range(10)]
                lines.append(f"{d},{h},{14000 + h}," + ",".join(map(str, z)) + f",{sum(z)},{sum(z) - 14000 - h}")
    path.write_text("\n".join(lines) + "\n")


def test_ieso_hours_are_eastern_standard_time(tmp_path):
    write_ieso(tmp_path / ieso.file_name("ontario", 2019), "ontario", ["2019-07-01", "2019-07-02"])
    load = ieso.prepare(tmp_path, 2019, 2019)
    assert list(load.columns) == ["ON"] and len(load) == 48
    assert load.index[0] == pd.Timestamp("2019-07-01 05:00")        # hour ending 1 EST began 00:00 EST, even in July
    assert load["ON"].iloc[0] == 14001 and load["ON"].iloc[-1] == 14024


def test_ieso_zonal_zero_hours_are_missing(tmp_path):
    write_ieso(tmp_path / ieso.file_name("zonal", 2019), "zonal", ["2019-07-01"], zero_hour=("2019-07-01", 10))
    raw = ieso.read_year(tmp_path / ieso.file_name("zonal", 2019))
    assert (raw.loc[pd.Timestamp("2019-07-01 14:00"), ieso.ZONES] == 0).all()
    load = ieso.prepare(tmp_path, 2019, 2019, "zonal", max_interp_hours=0)
    assert list(load.columns) == ieso.ZONES
    assert load.loc[pd.Timestamp("2019-07-01 14:00")].isna().all() and load.isna().sum().sum() == 10
    filled = ieso.prepare(tmp_path, 2019, 2019, "zonal")
    assert filled.loc[pd.Timestamp("2019-07-01 14:00"), "Northwest"] == 1010    # between hours ending 9 and 11


def test_ieso_download_checks():
    with pytest.raises(ValueError, match="kind"):
        ieso.download("hourly", 2003, 2004, "/nonexistent")
    with pytest.raises(ValueError, match="starts in 2003"):
        ieso.download("zonal", 2002, 2004, "/nonexistent")
