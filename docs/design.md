# Design

Terms used below:
- NYISO zones A to K; NYCA (New York Control Area) is the sum of the 11 zones.
- TGW: the Thermodynamic Global Warming simulations of the IM3 project, the source of acorn-julia's zonal temperature.
- EFS: NREL's Electrification Futures Study. GenX: the capacity-expansion model whose New York cases are built with
  PowerGenome, which takes demand from the EFS scenarios.
- OEDI: NREL's Open Energy Data Initiative, which hosts the ResStock and ComStock data. NOAA ISD-Lite: hourly
  weather-station observations. Hopper: the lab's computing cluster.

## Decisions

Decisions Vivek made, with dates:
- Day of week in the baseline network (2026-12-08). acorn-julia's baseline network computes the day of week but does
  not use it. The network of Doering, Anderson and Steinschneider (2023, Oxford Open Energy 2, oiad003,
  doi:10.1093/ooenergy/oiad003), which Liu et al. (2025) also used, takes day of week as an input.
- Zonal temperature in the building networks (2026-12-08), instead of the statewide mean. Temperature at each bus
  would need bus coordinates; zonal temperature does not, and sienna_ny's load series are zonal.
- Electrification scenarios vary the level and pace of electrification, not the technology (2026-12-08): "specific
  technologies aren't critical, and these can be coarse. We might change that in the future but not yet." One
  representative upgrade per sector supplies the hourly shape and temperature response, and the level supplies the
  size; a faster pace is a higher level reached by the model year. The choice of upgrade remains as a coarse second
  setting. Liu et al. (2025, Energy 335, 137937, doi:10.1016/j.energy.2025.137937, section 2.3) also chose their
  building and EV electrification rates coarsely, from 0.7 (slower than expected) to 1.05 (slight
  over-electrification): "The chosen range is somewhat arbitrary, as the primary aim is to understand the sensitivity
  of the overall system reliability to the electrification rate."
- The changes to the baseline network below, and this repository, which sienna_ny includes as a submodule
  (2026-12-08). The EV model will follow when one is chosen (open item 1).

The baseline network built from those decisions has:
- inputs: hour and day of year (UTC); each zone's temperature and its mean over the previous 24 hours; day of week
  in New York time (one-hot); a US federal holiday flag; the calendar year;
- no lagged load, so a weather year is predicted without recursion and without starting values;
- a year input fixed at the last training year when series are built, so every weather year is predicted at that
  year's load level;
- one multilayer perceptron with an output for each of the 11 zones (two hidden layers of 100 units, as in
  acorn-julia). Three are trained from different random seeds and their predictions averaged.

The building networks have:
- default upgrades ResStock 2024 release 2 upgrade 1 (ENERGY STAR air-source heat pump with electric backup) and
  ComStock 2024 release 1 upgrade 32 (NREL's Package 5: variable-speed heat pump rooftop units or heat pump boilers,
  with economizer, demand-controlled ventilation and energy recovery);
- a target equal to the upgrade's electricity increase over the baseline stock, summed over building types: the load
  added at full adoption;
- an electrification level for each sector and zone, built into the series, so that sienna_ny's `load_scaling` is 1.0
  for these components.

Upgrade 32 replaces acorn-julia's default, upgrade 31 (NREL's Package 4: wall and roof insulation, new windows, LED
lighting, and the same heat pump rooftop units or boilers, without economizer, demand-controlled ventilation or energy
recovery). The commercial series that sienna_ny ships for 1983 (`time_series/historical/load_comstock_1983.csv`) adds
2.8 TWh before `load_scaling`, against 52.4 TWh in its residential series (`load_resstock_1983.csv`). If it was made
with upgrade 31, as acorn-julia's default suggests, the lighting and envelope savings offset most of the heat pumps'
added load. What upgrade 32 adds in the same weather year has not been computed yet (open item 6).

The levels' targets can be the EFS scenario's added annual energy for residential and commercial space heating and
cooling, by zone. In the GenX case used with sienna_ny so far (NY_EnergyMasterPlan_v15, Current Policy, `Inputs_p3`,
model year 2040), PowerGenome resolves the scenario to "High electrification, moderate technology advancement" and
builds demand from 2012 load profiles, so the levels are calibrated in the 2012 weather year.

Choices made while building version 0.1 that Vivek has not reviewed:
- one network per sector, trained on the load summed over building types (acorn-julia has one per type), since all
  types in a sector share the same zone shares here;
- the building networks are trained on a temperature weighted by each zone's share of the sector's load, and applied
  to each zone with that zone's own temperature;
- day of week and holidays come from the 2019 calendar for every weather year, so that weekdays match the dates
  sienna_ny gives its series (`--calendar-year own` uses each weather year's calendar instead);
- the residential and commercial zone shares and bus participation factors are those of sienna_ny's `test_run`
  configs (made by acorn-julia's county-to-bus allocation), shipped as data;
- NREL's timestamps are read as local standard time, each marking the end of its 15-minute step. In the 2018 ComStock
  upgrade 32 warehouse aggregate, the first step ends at 00:15 on 1 January, 02:15 exists on 11 March, and 01:15
  occurs once on 4 November. No ResStock file has been checked;
- zonal temperature from TGW is made by acorn-julia's `tgw_to_zones` (which needs salem and geopandas); this package
  reads its output and does not repeat the extraction.

## Tests of the baseline network against observed load

The code and results are in `experiments/day_of_week/`: `dow_prep.py` builds the inputs, `dow_experiment.py` trains
and scores the networks, and `results_2016/` and `results_2019/` hold the tables (`metrics.csv` and others) from
2026-12-08. Both tests used NOAA ISD-Lite temperature at one airport per zone (the stations are listed in
`dow_prep.py`) instead of TGW, NYISO load for 2004-2019 (two of the stations start in 2004), and three training seeds.

Errors are the mean absolute percentage error of hourly NYCA load. Bias is the mean error as a percentage of mean
observed load, positive when the network predicts too much. Each cell gives the range over the three single-seed
networks, the mean in parentheses, and the mean bias. "In simulation" means acorn-julia's network was run as it runs
for a weather year, with its own daily means fed back as the lagged inputs.

| Test | This network | This network without the year input | acorn-julia's network, in simulation |
|---|---|---|---|
| 2016 held out (year input 2016) | 1.93-2.01% (1.98%), bias +0.20% | 2.61-2.82% (2.71%), bias +1.80% | 4.59-5.47% (5.00%), bias +1.25% |
| 2019 held out, trained on 2004-2018 (year input 2018) | 2.26-2.44% (2.34%), bias +0.89% | 4.29-4.60% (4.43%), bias +3.73% | 4.27-5.65% (4.97%), bias +2.86% |

The 2016 test also gave:
- weekday minus weekend load (means over non-holiday days): 1,508 MW against 1,520 MW observed; acorn-julia's network
  in simulation gives -76 MW;
- in the 100 hours of highest observed load, a mean error of -0.7% (acorn-julia's network in simulation: -4.6%);
- a bias by day type within 0.4%, except holidays (1.1%);
- the largest error in zone D: 6.5% (3.3% to 11.6% over seeds), against 15.9% (5.8% to 34.6%) for acorn-julia's
  network in simulation.

Day of week was also added to acorn-julia's recursive network, as the integer that acorn-julia computes from UTC time
or as New York day of week with holidays, three seeds each. In simulation, four of the six networks scored 2.2-2.7%,
but the other two diverged. Their daily mean load first exceeded 1.5 times the observed on 25 May and on 2 September
2016, and was still rising on 31 December, at about 1.9 million and 62 times the observed.

In the 2019 test, the weekly profile (mean load for each of the 168 hours of the week) had a root-mean-square error of
214 MW, and weekday minus weekend load was 1,398 MW against 1,356 MW observed.

The package's smoke test (`scripts/smoke_baseline.py`, the same data, 2016 held out, run 2026-12-08) scores the mean
of the three networks rather than each one: NYCA 1.85% (bias +0.14%), zone D 5.1%. Its previous-24-hour mean uses
whatever previous hours exist (the first hour of the record uses its own temperature), where the experiment required
18 of the 24; this changes only the first day of the record.

## Open items

1. EV load. As of 2026-12-08, Vivek is checking on an existing EV model. `ev.py` is a placeholder, and runs keep their
   own `load_ev` files.
2. Level targets. The levels still need targets: the EFS added energy by zone for residential and commercial heating
   and cooling, from the PowerGenome inputs of the v15 Current Policy case, calibrated in the 2012 weather year.
3. Water heating is not modeled. ResStock upgrade 11 (heat pump with electric backup, light-touch envelope and full
   appliance electrification with efficiency) reports the hot-water electricity change as its own column, and could
   supply a third component with its own level.
4. Zone shares and bus participation factors of the building load come from the shipped test_run configs.
   Regenerating them from NREL's sample counts for each county and building type in New York would let each type have
   its own zone shares.
5. Training on TGW. The released networks should be trained on acorn-julia's `zonal_T2C_historical_1980_2019.csv`
   (on Hopper), with NYISO load for 2002-2019; the tests above used airport temperatures.
6. Building networks on real data. `train-buildings` and `calibrate` have not yet been run on the full NREL downloads,
   so the energy that upgrade 32 adds is not yet known.
7. NREL releases. OEDI's READMEs mark both training releases superseded: ResStock 2024 release 2 by
   `2025/resstock_amy2018_release_1` and ComStock 2024 release 1 by `2024/comstock_amy2018_release_2` (read
   2026-12-08). Whether to retrain on them is open.
8. Distributed solar. NYISO's historical load is metered at the transmission level, so it is likely net of
   behind-the-meter solar installed by 2019 (not yet checked against a NYISO source). sienna_ny also subtracts its
   distributed solar from load (`FULL_SIMULATION.jl`), so some of that solar may be counted twice.
