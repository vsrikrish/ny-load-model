"""Does day of week improve acorn-julia's baseline load network? Retrain with and without it; evaluate on 2016.

Usage: python -I dow_experiment.py <data dir from dow_prep.py> <out dir> [seeds, default 0,1,2]

Replicates acorn-julia's MultiZoneLoadPredictor (src/python/load_model_multizone.py): one scikit-learn MLPRegressor
(hidden layers 100, 100; early_stopping; max_iter 5000) predicting all 11 zones from hour and day of year (UTC), each
zone's temperature, and each zone's average load on the previous one and two UTC days; StandardScaler on the inputs;
2016 held out. Variants:
  base      acorn-julia as it is
  dow_utc   + the integer day_of_week that acorn-julia computes (from UTC time) but does not use
  dow_local + day of week in New York time (one-hot) and a US federal holiday flag
  nolag_dow       no load lags: hour, day of year, each zone's temperature and its mean over the previous 24 hours,
                  NY day of week (one-hot) and holidays
  nolag_dow_year  nolag_dow + calendar year
An optional fourth argument lists the variants to run (comma-separated).
Three evaluations on 2016: "observed lags" (lag inputs from observed load, as acorn-julia's train() reports),
"free-running" (lags from the model's own predictions, day after day, as predict_future_loads() runs in simulation)
and "free-running, lag clipped" (the same, with each fed-back daily mean held within 0.9 x the training minimum and
1.1 x the training maximum for its zone). gain.csv gives each network's mean NYCA output with both lags scaled by
1.5, 2 and 3, relative to the observed lags.
Writes metrics.csv, daytype.csv, weekly.csv, gain.csv and predictions_seed<k>.parquet to <out>.
"""
import os
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
from pandas.tseries.holiday import USFederalHolidayCalendar
from sklearn.neural_network import MLPRegressor
from sklearn.preprocessing import StandardScaler

data, out = Path(sys.argv[1]), Path(sys.argv[2])
seeds = [int(s) for s in sys.argv[3].split(",")] if len(sys.argv) > 3 else [0, 1, 2]
only = sys.argv[4].split(",") if len(sys.argv) > 4 else None
out.mkdir(parents=True, exist_ok=True)
ZONES = list("ABCDEFGHIJK")
TEST = int(os.environ.get("DOW_TEST", "2016"))   # held-out year

load = pd.read_parquet(data / "load.parquet")
temp = pd.read_parquet(data / "temp.parquet")
for z in ZONES:                                   # long station gaps: other zones' mean + this zone's monthly offset
    miss = temp[z].isna()
    if miss.any():
        others = temp.drop(columns=[z]).mean(axis=1)
        offset = (temp[z] - others).groupby(temp.index.month).mean()
        temp.loc[miss, z] = others[miss] + temp.index[miss].month.map(offset).to_numpy()

t24 = temp.rolling(24, min_periods=18).mean().shift(1)    # mean of the previous 24 hours
df = load.join(temp.add_prefix("T2C_"), how="inner").join(t24.add_prefix("T24_")).dropna()
idx = df.index
df["hour"] = idx.hour
df["day_of_year"] = idx.day_of_year
df["year"] = idx.year
df["day_of_week"] = idx.day_of_week                 # acorn-julia's column: UTC
df["date"] = idx.normalize()                      # acorn-julia's days are UTC dates
local = idx.tz_localize("UTC").tz_convert("America/New_York")
ldate = local.normalize().tz_localize(None)
hol = USFederalHolidayCalendar().holidays(ldate.min(), ldate.max())
df["holiday"] = ldate.isin(hol).astype(float)
df["ldow"] = local.day_of_week
for k in range(7):
    df[f"ldow_{k}"] = (df["ldow"] == k).astype(float)
df["ldate"] = ldate
df["lhour"] = local.hour

daily = df.groupby("date")[ZONES].mean()
daily = daily.reindex(pd.date_range(daily.index.min(), daily.index.max(), freq="D"))
for lag in (1, 2):
    lagged = daily.shift(lag).add_prefix(f"lag{lag}_avg_")
    df = df.join(lagged, on="date")
df = df.dropna(subset=[f"lag2_avg_{z}" for z in ZONES])

TEMP = [f"T2C_{z}" for z in ZONES]
LAGS = [f"lag{l}_avg_{z}" for l in (1, 2) for z in ZONES]
BASE = ["hour", "day_of_year"] + TEMP + LAGS
DOW = [f"ldow_{k}" for k in range(7)] + ["holiday"]
NOLAG = ["hour", "day_of_year"] + TEMP + [f"T24_{z}" for z in ZONES] + DOW
VARIANTS = {"base": BASE, "dow_utc": BASE + ["day_of_week"], "dow_local": BASE + DOW,
            "nolag_dow": NOLAG, "nolag_dow_year": NOLAG + ["year"]}
if only:
    VARIANTS = {k: v for k, v in VARIANTS.items() if k in only}

train = df[df.index.year != TEST]
test = df[df.index.year == TEST]
obs = test[ZONES]


train_daily = daily[daily.index.year != TEST]
LO, HI = 0.9 * train_daily.min().to_numpy(), 1.1 * train_daily.max().to_numpy()


def free_run(model, scaler, cols, clip=False):
    """Predict 2016 day by day (UTC dates), feeding each day's predicted average back as the next day's lag.

    clip: hold the fed-back average within 0.9 x the lowest and 1.1 x the highest daily mean of the training years,
    per zone."""
    first = test["date"].min()
    lag1 = daily.loc[first - pd.Timedelta(days=1)].to_numpy()
    lag2 = daily.loc[first - pd.Timedelta(days=2)].to_numpy()
    preds = []
    for date, day in test.groupby("date", sort=True):
        X = day.copy()
        X[[f"lag1_avg_{z}" for z in ZONES]] = lag1
        X[[f"lag2_avg_{z}" for z in ZONES]] = lag2
        p = model.predict(scaler.transform(X[cols].to_numpy()))
        preds.append(pd.DataFrame(p, index=day.index, columns=ZONES))
        nxt = p.mean(axis=0)
        lag2, lag1 = lag1, (np.clip(nxt, LO, HI) if clip else nxt)
    return pd.concat(preds)


def lag_gain(model, scaler, cols):
    """Mean NYCA prediction over 2016 with both lags scaled by k, relative to k = 1 (observed lags)."""
    base = model.predict(scaler.transform(test[cols].to_numpy())).sum(axis=1).mean()
    out = {}
    for k in (1.5, 2.0, 3.0):
        X = test.copy()
        X[LAGS] = X[LAGS] * k
        out[f"gain_x{k}"] = model.predict(scaler.transform(X[cols].to_numpy())).sum(axis=1).mean() / base
    return out


def daytype(ix):
    d = test.loc[ix]
    return np.select([d["holiday"] > 0, d["ldow"] == 5, d["ldow"] == 6, d["ldow"] == 0],
                     ["holiday", "Saturday", "Sunday", "Monday"], "Tuesday-Friday")


metrics, dtypes, weekly, gains = [], [], [], []
for seed in seeds:
    allp = {}
    for name, cols in VARIANTS.items():
        t0 = time.time()
        scaler = StandardScaler().fit(train[cols].to_numpy())
        model = MLPRegressor(hidden_layer_sizes=(100, 100), early_stopping=True, max_iter=5000, random_state=seed)
        model.fit(scaler.transform(train[cols].to_numpy()), train[ZONES].to_numpy())
        fits = {"observed lags": pd.DataFrame(model.predict(scaler.transform(test[cols].to_numpy())),
                                              index=test.index, columns=ZONES),
                "free-running": free_run(model, scaler, cols),
                "free-running, lag clipped": free_run(model, scaler, cols, clip=True)}
        gains.append(dict(seed=seed, variant=name, **lag_gain(model, scaler, cols)))
        print(f"seed {seed} {name}: {model.n_iter_} iterations, {time.time() - t0:.0f} s", flush=True)
        for mode, p in fits.items():
            allp[(name, mode)] = p
            for z in ZONES + ["NYCA"]:
                y = obs.sum(axis=1) if z == "NYCA" else obs[z]
                f = p.sum(axis=1) if z == "NYCA" else p[z]
                e = f - y
                metrics.append(dict(seed=seed, variant=name, mode=mode, zone=z, rmse_mw=np.sqrt((e ** 2).mean()),
                                    mape_pct=100 * (e.abs() / y).mean(), bias_pct=100 * e.mean() / y.mean(),
                                    r2=1 - (e ** 2).sum() / ((y - y.mean()) ** 2).sum(),
                                    peak_err_pct=100 * (f.max() - y.max()) / y.max(),
                                    top100_err_pct=100 * (f[y.nlargest(100).index] - y.nlargest(100)).mean()
                                    / y.nlargest(100).mean()))
            y, f = obs.sum(axis=1), p.sum(axis=1)
            g = pd.DataFrame({"y": y, "f": f, "type": daytype(y.index)})
            for t, h in g.groupby("type"):
                dtypes.append(dict(seed=seed, variant=name, mode=mode, daytype=t, hours=len(h),
                                   bias_pct=100 * (h.f - h.y).mean() / h.y.mean(),
                                   mape_pct=100 * ((h.f - h.y).abs() / h.y).mean()))
            w = pd.DataFrame({"y": y, "f": f, "ldow": test["ldow"], "lhour": test["lhour"]})
            w = w[test["holiday"] == 0].groupby(["ldow", "lhour"])[["y", "f"]].mean()
            weekly.append(dict(seed=seed, variant=name, mode=mode,
                               weekly_profile_rmse_mw=np.sqrt(((w.f - w.y) ** 2).mean()),
                               weekend_dip_obs_mw=w.y.xs(slice(0, 4), level=0, drop_level=False).mean()
                               - w.y.loc[[5, 6]].mean(),
                               weekend_dip_model_mw=w.f.xs(slice(0, 4), level=0, drop_level=False).mean()
                               - w.f.loc[[5, 6]].mean()))
    pr = pd.concat({f"{v}|{m}": p for (v, m), p in allp.items()}, axis=1)
    pr[("obs", "NYCA")] = obs.sum(axis=1)
    pr.to_parquet(out / f"predictions_seed{seed}.parquet")

pd.DataFrame(metrics).to_csv(out / "metrics.csv", index=False)
pd.DataFrame(dtypes).to_csv(out / "daytype.csv", index=False)
pd.DataFrame(weekly).to_csv(out / "weekly.csv", index=False)
pd.DataFrame(gains).to_csv(out / "gain.csv", index=False)
print("done")
