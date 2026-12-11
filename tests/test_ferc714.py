import pandas as pd
import pytest

from ny_load_model import ferc714, weather


def write_table(tmp_path, rows):
    df = pd.DataFrame(rows, columns=["respondent_id_ferc714_csv", "datetime_utc", "demand_reported_mwh"])
    df["datetime_utc"] = pd.to_datetime(df["datetime_utc"])
    df.to_parquet(tmp_path / ferc714.file_name())


def test_to_utc_reads_2016_on_as_prevailing_time():
    t = pd.DatetimeIndex(["2015-07-01 05:00", "2016-01-15 05:00", "2016-07-01 05:00", "2016-03-13 07:00"])
    out = ferc714.to_utc(t)
    assert out[0] == pd.Timestamp("2015-07-01 05:00")      # through 2015: PUDL's time
    assert out[1] == pd.Timestamp("2016-01-15 05:00")      # standard time: unchanged
    assert out[2] == pd.Timestamp("2016-07-01 04:00")      # daylight saving time: one hour earlier
    assert pd.isna(out[3])                                 # 02:00 on 13 March 2016 did not exist


def test_prepare(tmp_path):
    july = pd.date_range("2016-07-01 05:00", periods=6, freq="h")
    rows = [(ferc714.PJM_RESPONDENT, t, v) for t, v in zip(july, [1.0, 2.0, 0.0, 4.0, 5.0, 6.0])]
    rows += [(999, t, 100.0) for t in july]                 # another planning area
    write_table(tmp_path, rows)
    load = ferc714.prepare(tmp_path, 2016, 2016)
    assert list(load.columns) == ["PJM"]
    assert load.index[0] == pd.Timestamp("2016-07-01 04:00")
    assert load["PJM"].tolist() == [1.0, 2.0, 3.0, 4.0, 5.0, 6.0]      # the 0 MW hour is interpolated


def test_prepare_needs_pjm_rows(tmp_path):
    write_table(tmp_path, [(999, "2016-07-01 05:00", 1.0)])
    with pytest.raises(ValueError, match="PJM"):
        ferc714.prepare(tmp_path, 2016, 2016)


def test_pooled_pjm_weights():
    pooled = weather.read_neighbor_weights("PJM")
    east, rest = weather.read_neighbor_weights("PJM_East"), weather.read_neighbor_weights("PJM_Rest")
    assert len(pooled) == len(east) + len(rest)
    assert set(pooled["zone"]) == {"PJM"}
    assert pooled["weight"].sum() == pytest.approx(east["weight"].sum() + rest["weight"].sum())
    cells = sorted(set("x" + pooled["x"].astype(str) + "_y" + pooled["y"].astype(str)))
    temp = weather.zone_temperature(pd.DataFrame(1.5, index=range(2), columns=cells), pooled)
    assert list(temp.columns) == ["PJM"]
    assert temp["PJM"].tolist() == pytest.approx([1.5, 1.5])
