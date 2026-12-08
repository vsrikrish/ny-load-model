# Day-of-week experiment (2026-12-08)

Does day of week improve acorn-julia's baseline load network, and does a network without lagged load do better?
`docs/design.md` reports the results.

1. `dow_prep.py` builds hourly NYISO zonal load and airport temperature per zone (NOAA ISD-Lite), in UTC, from
   NYISO's palIntegrated zip files and the ISD-Lite station files.
2. `dow_experiment.py` trains acorn-julia's network and the variants on every year but the test year
   (`DOW_TEST`, default 2016) and scores them on the test year.
3. `dow_summary.py` prints the tables and draws `weekly_profile.png`.

Each script's docstring gives its arguments. `results_2016/` and `results_2019/` hold the tables the scripts wrote
(the hourly predictions, 67 MB, are not kept). The scripts were run outside this package, with scikit-learn and
pandas, before the package existed.
