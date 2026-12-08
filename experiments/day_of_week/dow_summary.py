"""Summarize dow_experiment.py output: seed-averaged tables and a weekly-profile figure for 2016.

Usage: python -I dow_summary.py <out dir from dow_experiment.py>
Prints NYCA and per-zone metrics, bias by day type, weekly-profile error and the weekend dip; writes
weekly_profile.png (mean load by NY-time day of week and hour, holidays excluded, observed vs each variant).
"""
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from pandas.tseries.holiday import USFederalHolidayCalendar

out = Path(sys.argv[1])
pd.set_option("display.width", 220)
pd.set_option("display.max_columns", None)
ORDER = ["base", "dow_utc", "dow_local", "nolag_dow", "nolag_dow_year"]

m = pd.read_csv(out / "metrics.csv")
VARS = [v for v in ORDER if v in set(m.variant)]
print("seeds:", sorted(m.seed.unique()))
agg = m.groupby(["mode", "zone", "variant"])[["rmse_mw", "mape_pct", "bias_pct", "r2", "peak_err_pct",
                                              "top100_err_pct"]].mean()
spread = m.groupby(["mode", "zone", "variant"])[["rmse_mw", "mape_pct"]].agg(["min", "max"])
MODES = ["observed lags", "free-running", "free-running, lag clipped"]
for mode in MODES[1:]:
    print(f"\n== NYCA by seed, {mode}: RMSE (MW) | MAPE (%)")
    t = m[(m["mode"] == mode) & (m.zone == "NYCA")]
    print(pd.concat([t.pivot(index="seed", columns="variant", values="rmse_mw")[VARS].round(0),
                     t.pivot(index="seed", columns="variant", values="mape_pct")[VARS].round(2)], axis=1,
                    keys=["RMSE", "MAPE"]).to_string())
for mode in MODES:
    print(f"\n== NYCA, {mode} (mean over seeds; min-max of RMSE and MAPE across seeds)")
    t = agg.loc[(mode, "NYCA")].reindex(VARS)
    t["rmse_range"] = [f"{spread.loc[(mode, 'NYCA', v), ('rmse_mw', 'min')]:.0f}-"
                       f"{spread.loc[(mode, 'NYCA', v), ('rmse_mw', 'max')]:.0f}" for v in VARS]
    t["mape_range"] = [f"{spread.loc[(mode, 'NYCA', v), ('mape_pct', 'min')]:.2f}-"
                       f"{spread.loc[(mode, 'NYCA', v), ('mape_pct', 'max')]:.2f}" for v in VARS]
    print(t.round(2).to_string())
    print(f"\n== MAPE (%) by zone, {mode}")
    z = agg.loc[mode]["mape_pct"].unstack("variant")[VARS]
    z["dow_local - base"] = z["dow_local"] - z["base"]
    print(z.round(2).to_string())

d = pd.read_csv(out / "daytype.csv")
order = ["Monday", "Tuesday-Friday", "Saturday", "Sunday", "holiday"]
for mode in MODES:
    print(f"\n== NYCA bias (%) by NY-time day type, {mode}")
    t = d[d["mode"] == mode].groupby(["daytype", "variant"])["bias_pct"].mean().unstack()[VARS].reindex(order)
    t["hours"] = d[(d["mode"] == mode) & (d.variant == "base") & (d.seed == d.seed.min())].set_index("daytype") \
        .reindex(order)["hours"]
    print(t.round(2).to_string())
    print(f"\n== NYCA MAPE (%) by NY-time day type, {mode}")
    print(d[d["mode"] == mode].groupby(["daytype", "variant"])["mape_pct"].mean().unstack()[VARS].reindex(order)
          .round(2).to_string())

w = pd.read_csv(out / "weekly.csv")
print("\n== weekly profile (holidays excluded): RMSE of mean day-of-week x hour profile, and weekday-minus-weekend")
g = out / "gain.csv"
if g.exists():
    print("\n== mean NYCA output with both lags scaled by k, relative to observed lags (by seed)")
    print(pd.read_csv(g).set_index(["variant", "seed"]).sort_index().round(2).to_string())
print(w.groupby(["mode", "variant"])[["weekly_profile_rmse_mw", "weekend_dip_obs_mw", "weekend_dip_model_mw"]]
      .mean().round(0).to_string())

# figure: mean weekly profile in simulation mode (lags from the model's own predictions), NYCA, seed-averaged
preds = [pd.read_parquet(f) for f in sorted(out.glob("predictions_seed*.parquet"))]
obs = preds[0][("obs", "NYCA")]
local = obs.index.tz_localize("UTC").tz_convert("America/New_York")
ldate = local.normalize().tz_localize(None)
hol = USFederalHolidayCalendar().holidays(ldate.min(), ldate.max())
keep = ~ldate.isin(hol)
key = [local.day_of_week[keep], local.hour[keep]]
LINES = [("base", "free-running", "#d95f02", "acorn-julia as it is"),
         ("dow_local", "free-running, lag clipped", "#7570b3",
          "+ NY day of week and holidays (load lags fed back, held to the historical range)"),
         ("nolag_dow_year", "free-running", "#1b9e77",
          "NY day of week, holidays, previous 24 h temperature and year; no load lags")]
fig, ax = plt.subplots(figsize=(10, 5.0))
x = np.arange(168)
ax.plot(x, obs[keep].groupby(key).mean().to_numpy() / 1000, color="black", lw=2.4, label="observed")
for v, mode, c, lab in LINES:
    if f"{v}|{mode}" not in preds[0].columns.get_level_values(0):
        continue
    f = np.mean([p[f"{v}|{mode}"].sum(axis=1)[keep].groupby(key).mean().to_numpy() for p in preds], axis=0)
    ax.plot(x, f / 1000, color=c, lw=1.5, label=lab)
ax.set_title("Mean NYCA load by hour of the week, 2016, simulated day by day", loc="left", fontsize=11, pad=70)
ax.set_ylabel("NYCA load (GW)")
for k in range(1, 7):
    ax.axvline(24 * k, color="0.85", lw=0.8, zorder=0)
ax.spines[["top", "right"]].set_visible(False)
ax.set_xticks(24 * np.arange(7) + 12, ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"])
ax.set_xlim(-1, 168)
ax.set_xlabel("New York time; federal holidays excluded; mean of 3 training seeds")
ax.legend(frameon=False, fontsize=9, ncol=1, loc="lower left", bbox_to_anchor=(0, 1.0))
fig.tight_layout()
fig.savefig(out / "weekly_profile.png", dpi=150)
print("\nwrote", out / "weekly_profile.png")
