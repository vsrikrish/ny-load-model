# ny-load-model

ny-load-model builds hourly electricity load for New York's 11 NYISO zones (A to K) from weather, for
[sienna_ny](https://github.com/vsrikrish/sienna_ny), a production-cost model of the New York grid. For each weather
year it writes sienna_ny's load series (`load_<component>_<year>.csv`). For a run, it also writes the zone shares and
bus participation factors that spread each zone's load over buses (`config/load/load_<component>_config.csv`).

sienna_ny's load has four components, and this package writes three of them:
- **baseline**: electricity use at the level of the last training year (2019 with the commands below), from neural
  networks trained on NYISO's historical zonal load and zonal temperature;
- **residential** and **commercial**: the electricity that an NREL upgrade adds, from networks trained on NREL's
  ResStock and ComStock load profiles, times an electrification level for each zone. An upgrade is a set of measures
  applied to every modeled building; the defaults are ResStock upgrade 1 and ComStock upgrade 32;
- **EV**: not yet included. A sienna_ny run keeps its own `load_ev` files.

An electrification level of 1 is full adoption: every building in the NYISO region takes the upgrade. Levels can be
set directly, or calibrated so that the upgrade adds a target annual energy (TWh) in one weather year, such as the
building electrification of an Electrification Futures Study (EFS) scenario. The series already hold each component
at the size a scenario needs (the baseline at its last training year's level, the building components at their
levels), so the run's `simulation.json` should set `load_scaling` to 1.0 for `base`, `res` and `com`.

Zonal temperatures come from [acorn-julia](https://github.com/srikrishnan-lab/acorn-julia). It averages the 2 m
temperature of the Thermodynamic Global Warming (TGW) simulations, from the IM3 project (Integrated Multisector
Multiscale Modeling), over each NYISO zone (`climate_utils.tgw_to_zones`) and writes `zonal_T2C_<experiment>.csv`.

## Differences from acorn-julia's load model

The model follows acorn-julia's (`src/python/load_model_multizone.py` and `building_elec_model.py`). The differences
are listed here; `docs/design.md` gives the evidence, and marks the choices that have not yet been reviewed.
- The baseline network takes no lagged load. In its place are each zone's mean temperature over the previous 24
  hours, the day of week in New York time (one-hot), a US federal holiday flag and the calendar year. When series are
  built, the year is fixed at the last training year (`--baseline-year` sets another). acorn-julia's network feeds
  its own daily means back as the next day's lagged inputs. In a 2016 test, that feedback gave a weekday-minus-weekend
  load of -76 MW (1,520 MW observed), and two of six networks trained with day of week diverged.
- Predictions are the mean of networks trained from three random seeds by default (`--seeds`).
- NYISO's local timestamps are converted to UTC with the file's EST/EDT column. acorn-julia averages the two 01:00
  hours of the November change into one.
- There is one building network per sector, trained on the load summed over building types; acorn-julia trains one
  per building type.
- The building networks are trained on a load-weighted New York temperature (each zone weighted by its share of the
  sector's added load) and applied to each zone with that zone's own temperature. Each zone's output is multiplied by
  a scale, set so that the zone's 2018 total equals NREL's for the counties in it (for ComStock, the total for
  January, February and December). acorn-julia trains and applies the networks with the unweighted mean of zonal
  temperature and multiplies the output by each zone's share. The networks' inputs also include day of week and
  holidays.
- A county's weight in the building load is the electricity the upgrade adds there, from NREL's per-building annual
  results for New York. acorn-julia splits each building type's statewide load over counties by their number of NREL
  sample buildings of that type. `docs/design.md` compares the resulting zone shares with those of sienna_ny's
  `test_run` configs.
- NREL's 15-minute timestamps are read as standard time, each marking the end of its step. acorn-julia reads them as
  New York clock time, which switches to daylight saving time from March to November, and assigns each step to the
  hour it starts in. Its hours therefore run 15 minutes early all year, and another hour early from March to
  November.
- The default commercial upgrade is ComStock 32 (heat pumps with ventilation measures) instead of acorn-julia's 31,
  which also includes lighting and envelope measures whose savings offset part of its heat pumps' added load.
- The electrification level is a multiplier for each sector and zone, built into the series. acorn-julia's runs
  scale ResStock to half of a GenX case's peak load and apply the same factor to ComStock
  (`runs/low_RE_high_elec_iter0/construct_inputs.ipynb`, commit 5276057).
- Day of week and holidays come from one calendar for every weather year: 2019 by default, because sienna_ny labels
  every weather year's series with 2019 dates.
- The county tables behind the zone shares and bus participation factors are shipped (`src/ny_load_model/data/`), so
  the package needs no geopandas or shapefiles. `scripts/make_county_increase.py` and `scripts/make_county_buses.py`
  rebuild them.

## Install

As a submodule of sienna_ny, from the sienna_ny root:

```
git submodule add https://github.com/vsrikrish/ny-load-model.git ny-load-model
uv add --editable --no-workspace ./ny-load-model
```

On its own: `uv sync`, then `uv run pytest` to run the tests.

## Commands

Each command has `--help`. These commands build sienna_ny's files from acorn-julia's historical TGW temperatures:

```
# NYISO load, 2002-2019, in UTC
ny-load-model download-nyiso --years 2002-2019 --zip-dir data/nyiso/zips --out data/nyiso/load.parquet

# baseline network (trains on the years with both load and temperature: 2002-2019)
ny-load-model train-baseline --load data/nyiso/load.parquet \
    --temperature zonal_T2C_historical_1980_2019.csv --out models/baseline.pkl

# building networks (NREL NYISO aggregates, 2018 weather; downloads to the cache on first use). Each zone's 2018
# total comes from the shipped county table, which holds ResStock upgrade 1 and ComStock upgrades 31 and 32. For
# another upgrade, rerun scripts/make_county_increase.py with every upgrade the table should keep, since it rewrites
# the table with only those given
ny-load-model train-buildings --stock resstock --cache-dir data/nrel \
    --temperature zonal_T2C_historical_1980_2019.csv --out models/resstock_up01.pkl
ny-load-model train-buildings --stock comstock --cache-dir data/nrel \
    --temperature zonal_T2C_historical_1980_2019.csv --out models/comstock_up32.pkl

# levels that make the upgrade add a target energy in one weather year
# (TWh: one statewide number, or a CSV with columns zone and twh)
ny-load-model calibrate --model models/resstock_up01.pkl --temperature zonal_T2C_historical_1980_2019.csv \
    --year 2012 --target-twh targets_res.csv --out levels_res.csv

# sienna_ny files for every weather year
ny-load-model build --temperature zonal_T2C_historical_1980_2019.csv --years 1980-2019 \
    --series-dir time_series/historical --config-dir runs/<run>/config/load \
    --baseline-model models/baseline.pkl \
    --resstock-model models/resstock_up01.pkl --resstock-level levels_res.csv \
    --comstock-model models/comstock_up32.pkl --comstock-level 0.1
```

`build` also writes `load_summary.csv` (annual energy and peak by year and component) to the series directory.
Saved models are pickles with a `.json` file beside them that lists the inputs, training years and library
versions. Load only model files you made, since unpickling a file runs code in it.

## Package layout

| Module | Contents |
|---|---|
| `nyiso` | download NYISO's integrated real-time actual load (palIntegrated) and convert it to hourly UTC load by zone |
| `weather` | read zonal temperature; previous-24-hour means; gap filling for station records |
| `timefeatures` | time conventions, New York day of week and holidays, sienna_ny's 2019 calendar |
| `networks` | perceptrons trained from several seeds and averaged; saving and loading models |
| `baseline` | the baseline network |
| `buildings` | NREL downloads and the residential and commercial networks |
| `levels` | electrification levels and their calibration |
| `allocation` | zone shares and bus participation factors |
| `sienna` | writers for sienna_ny's series and configs |
| `build` | weather years in, sienna_ny files out |
| `ev` | placeholder for the EV model |
| `cli` | the `ny-load-model` command |

`docs/design.md` records the decisions behind the model, its tests against observed load, and the open items.
`experiments/day_of_week/` holds the code and results of those tests.
