# Design

Terms used below:
- NYISO zones A to K; NYCA (New York Control Area) is the sum of the 11 zones.
- TGW: the Thermodynamic Global Warming simulations of the IM3 project, the source of acorn-julia's zonal temperature.
- EFS: NREL's Electrification Futures Study. GenX: the capacity-expansion model whose New York cases are built with
  PowerGenome, which takes demand from the EFS scenarios.
- IPM regions: the regions of EPA's Integrated Planning Model, from which PowerGenome builds its model regions.
- OEDI: NREL's Open Energy Data Initiative, which hosts the ResStock and ComStock data. NOAA ISD-Lite: hourly
  weather-station observations. Hopper: the lab's computing cluster.
- HDD and CDD: heating and cooling degree days, a day's mean temperature below or above 18 °C.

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
- Zone shares of the building load from NREL's county results, replacing those of sienna_ny's `test_run` configs
  (2026-12-09).
- Zonal load from NYISO's measurements rather than GenX's (2026-12-09): "I'd rather stick with NYISO's measured load
  data than GenX's." GenX's zonal demand follows population (see "Comparison with the GenX case's demand").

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
- an electrification level for each sector, either built into the series, where it can differ by zone and
  sienna_ny's `load_scaling` is 1.0 for these components, or set as sienna_ny's `load_scaling`, one level for all
  zones, with the series written at full adoption.

Upgrade 32 replaces acorn-julia's default, upgrade 31 (NREL's Package 4: wall and roof insulation, new windows, LED
lighting, and the same heat pump rooftop units or boilers, without economizer, demand-controlled ventilation or energy
recovery). sienna_ny's shipped 1983 residential series (`time_series/historical/load_resstock_1983.csv`) adds 52.4 TWh
before `load_scaling`, close to the 56.3 TWh that ResStock upgrade 1 adds at full adoption in the same weather year,
so the shipped building series are probably at or near full adoption. The shipped commercial series
(`load_comstock_1983.csv`) adds 2.76 TWh, is at or above zero in every zone and hour, and adds 0.007 TWh from June to
August. The networks trained on TGW temperatures give, for 1983 at full adoption on the 2019 calendar, 2.28 TWh for
upgrade 32 (-1.09 TWh from June to August) and -1.89 TWh for upgrade 31 (-2.48 TWh from June to August). Both
upgrades save electricity in summer, through cooling and fan savings and, in upgrade 31, lighting savings; the
shipped series has no summer savings, so its summer load matches neither upgrade.

The levels' targets can be the EFS scenario's added annual energy for residential and commercial space heating and
cooling. In the GenX case used with sienna_ny so far (NY_EnergyMasterPlan_v15, Current Policy, `Inputs_p3`, model
year 2040), PowerGenome resolves the scenario to "High electrification, moderate technology advancement" and builds
demand from 2012 load profiles, so the levels are calibrated in the 2012 weather year. In that case each GenX zone's
share of New York's demand is close to its population share (see "Comparison with the GenX case's demand"), so
zonal targets taken from it would split the added load by population rather than by where NREL's buildings add it.

Choices made while building version 0.1 that Vivek has not reviewed:
- one network per sector, trained on the load summed over building types (acorn-julia has one per type), since all
  types in a sector share the same zone shares here;
- the building networks are trained on a temperature weighted by each zone's share of the sector's added load, and
  applied to each zone with that zone's own temperature; each zone's output is multiplied by a scale that makes the
  zone's 2018 total equal NREL's (for ComStock, its total for January, February and December);
- day of week and holidays come from the 2019 calendar for every weather year, so that weekdays match the dates
  sienna_ny gives its series (`--calendar-year own` uses each weather year's calendar instead);
- each county's weight in the building load is the electricity the upgrade adds there over the target period (all of
  2018 for ResStock; January, February and December for ComStock), and its load is spread over buses as acorn-julia's
  `assign_loads_to_bus` spreads it;
- the levels' targets are for New York as a whole, and this model is compared with GenX's demand only for New York as
  a whole;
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
18 of the 24; this changes only the first day of the record. With the networks trained on TGW temperatures instead of
airport temperatures, and on NYISO load for 2002-2019 instead of 2004-2019 (`scripts/hopper/train_tgw.sbatch`, run
2026-12-09), the same test gives NYCA 2.22% (bias +0.28%) and zone D 5.6% (bias +5.0%).

## Comparison with sienna_ny's shipped baseline

The table compares the baseline series for the 1983 TGW weather year on the 2019 calendar, built 2026-12-09 from the
baseline network trained on TGW, with sienna_ny's `time_series/historical/load_baseline_1983.csv` and with NYISO's
measured load in 2019:

| | This network | Shipped | Shipped x 1.1014 (`test_run`'s `load_scaling` until 2026-12-09) | NYISO 2019 |
|---|---|---|---|---|
| Annual TWh | 156.0 | 166.9 | 183.8 | 155.8 |
| Peak MW | 31,789 (16 July) | 30,636 (16 July) | 33,743 | 30,397 (20 July) |
| Peak MW, December-February | 25,174 | 25,676 | 28,280 | 24,728 |
| Zone D TWh | 4.73 | 6.06 | 6.68 | 4.82 |

- The shipped series has almost no weekly cycle: its mean load on each day of the week is within 1.2% of its mean over
  all days, on the 2019 calendar or on 1983's. This network's Saturdays are 4.5% and its Sundays 7.5% below its mean.
- The shipped series' annual energy is above NYISO's in every year from 2009 to 2019 (155.8-163.5 TWh); in NYISO's
  record from 2004, only 2005, 2007 and 2008 (165.6-167.3 TWh) come near it. Its zone D energy, 6.06 TWh, is above
  NYISO's zone D energy in every year from 2014 to 2019 (4.32-4.84 TWh). This network is within 2.1% of NYISO's 2019
  energy in every zone.
- Hour by hour on the 2019 calendar, the two 1983 series have a correlation of 0.90 statewide and 0.44 in zone D.
- On the 2019 calendar, 16 July 1983, the hottest day, is a Tuesday instead of a Saturday. This network gives
  31,789 MW on that day on the 2019 calendar, its 1983 peak, and 28,748 MW on 1983's calendar, where its 1983 peak is
  30,001 MW, on 6 September.

## Zone shares of the building load

The building load is spread over zones and buses by the electricity each upgrade adds in each New York county at full
adoption in 2018 weather, summed over NREL's sample buildings with their weights (`county_increase.csv`, from NREL's
per-building annual results). Its annual New York totals equal those of the NYISO hourly aggregates the networks are
trained on, and its January, February and December totals are within 0.5% of theirs. Each county's load is assigned
to buses as in acorn-julia's `assign_loads_to_bus` (`county_buses.csv`). Westchester is the only county split between
zones, half to H and half to I.

acorn-julia instead splits each building type's statewide load over counties by their number of NREL sample
buildings of that type. A county's share then does not depend on how much its buildings add compared with buildings
of the same type elsewhere. The table gives each zone's share in percent, with the shares in sienna_ny's `test_run`
configs:

| Zone | A | B | C | D | E | F | G | H | I | J | K |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Residential, `test_run` | 11.7 | 7.9 | 11.5 | 1.7 | 5.9 | 8.2 | 11.8 | 2.3 | 2.3 | 15.3 | 21.4 |
| Residential, ResStock upgrade 1, 2018 | 14.6 | 7.8 | 11.7 | 1.4 | 5.9 | 7.6 | 8.9 | 2.7 | 2.7 | 19.1 | 17.7 |
| Commercial, `test_run` | 8.6 | 5.0 | 9.1 | 1.6 | 6.0 | 8.1 | 7.0 | 7.0 | 11.4 | 31.9 | 4.4 |
| Commercial, ComStock upgrade 32, Jan, Feb and Dec 2018 | 11.3 | 8.2 | 10.2 | 0.3 | 6.1 | 8.7 | 6.5 | 2.3 | 2.3 | 30.8 | 13.3 |

Zone J has 42% of New York's dwellings, 61% of them in buildings with five or more units. A dwelling there adds
3,120 kWh on average, against 7,700-11,850 kWh in the other zones, so J has 19.1% of the residential increase.
acorn-julia's method applied to the same files gives J 18.9% of the residential increase and K 14.9% of the
commercial. `test_run`'s configs were therefore not made from these files with acorn-julia's current method; which
inputs they came from has not been identified.

The commercial target period is January, February and December. ComStock's annual increase is the heat pumps' added
heating load minus their cooling and fan savings (and, in upgrade 31, lighting savings). Upgrade 32 adds 4.54 TWh for
heating and 2.39 TWh in all. Upgrade 31 adds 4.51 TWh for heating and -1.52 TWh in all, and its zone shares of the
annual increase range from -8.3% (A) to 67.5% (J). The winter increase is the upgrade's monthly consumption minus the
baseline's; ComStock's annual files have monthly totals, and ResStock's do not.

A zone's load is a scale times the network's output for the zone's own temperature. Using the zone's share as its
scale would count the zone's climate twice: the share already reflects the zone's 2018 weather, and the network
responds to the zone's temperature again. In 2018, the residential network's output summed over the year at zone J's
temperature is 0.64 of its mean over zones (zone D: 1.45). With shares as scales, J would get 13.1% of the increase
instead of 19.1%. The scales are therefore set after training, so that each zone's total over the target period (all
of 2018 for ResStock; January, February and December for ComStock) equals NREL's. With these scales, and the networks
trained on airport temperatures:
- by construction, ResStock upgrade 1 adds NREL's 58.43 TWh in 2018 (the network trained with `test_run`'s shares
  and no scales gave 60.95 TWh). Its 2018 peak at full adoption is 63,958 MW, against 69,727 MW in the aggregates;
- ComStock upgrade 32 matches NREL's winter totals in every zone by construction. Over 2018 it adds 2.18 TWh against
  NREL's 2.39, and J gets 12.5% of the annual increase against NREL's 24.6%. All zones share one network, so the
  network's savings from March to November, relative to its winter heating load, depend only on a zone's
  temperature, not on its buildings. J's scale, set by its winter heating, gives J 0.49 TWh of net savings from March
  to November, against 0.17 TWh in NREL's data (open item 4). Upgrade 31 adds -2.11 TWh over 2018 against NREL's
  -1.52.

With the networks trained on TGW temperatures (2026-12-09), the same checks give:
- ResStock upgrade 1: a 2018 peak of 69,399 MW against NREL's 69,727 MW;
- ComStock upgrade 32: 2.22 TWh over 2018 against NREL's 2.39, with 19.1% of the annual increase in J against NREL's
  24.6%;
- ComStock upgrade 31: -2.00 TWh over 2018 against NREL's -1.52.

## Comparison with the GenX case's demand

In the GenX case, each GenX zone's share of New York's 2040 energy is within 2.2 percentage points of its share of
New York's population. NYISO's measured load gives zone J 33.1%, against GenX's 43.8%. The table merges NYISO zones
as GenX does:

| Zone | A | B | C&E | D | F | G-I | J | K |
|---|---|---|---|---|---|---|---|---|
| GenX 2040 energy, % | 7.0 | 5.3 | 10.5 | 1.2 | 6.5 | 11.7 | 43.8 | 14.0 |
| Population (ResStock occupants), % | 8.4 | 5.5 | 10.8 | 0.8 | 6.0 | 12.5 | 41.6 | 14.3 |
| NYISO load, 2004-2019, % | 9.8 | 6.2 | 15.0 | 3.4 | 7.3 | 11.8 | 33.1 | 13.6 |

PowerGenome's `state_demand_to_region` (in `load_construction.py`, commit 3d3ce24 of 24 November 2026) allocates
each state's EFS electrification profiles to IPM regions by population share. The base load comes from a separate
table of EFS load by region (`load_curves_nrel_efs`), whose regional split was not read. The GenX case was built with
an older PowerGenome than that commit (the line numbers in the case's `log.txt` differ). The population split of all
of GenX's demand is therefore inferred from the table; the code shows it only for the electrification profiles.

For New York as a whole in 2012 weather, GenX's demand exceeds the baseline network's prediction by 38.74 TWh. A
regression of the daily mean excess on HDD, CDD and a weekend indicator gives a heating slope of 240.2 MW per HDD. In
the same regression, the residential and commercial (upgrade 32) networks at full adoption add 45.06 TWh and 929.1 MW
per HDD. A level of 0.259 therefore matches GenX's heating slope and adds 11.65 TWh. The other 27.09 TWh of GenX's
added demand has no HDD slope in this regression (open item 2). All the networks here were trained on airport
temperatures. The building networks add 45.06 TWh in 2012 against 60.61 TWh in 2018, and 2012 had 2,480 HDD against
2,935 (New York's zone temperatures weighted by GenX's zonal energy).

## Neighboring regions' load data

The GenX case's neighbor zones are NENG_Rest (all of ISO-NE), PJM_East (IPM regions PJM_EMAC and PJM_SMAC), PJM_Rest
(PJM_PENE, PJM_WMAC, PJM_ATSI, PJM_AP, PJM_COMD, PJM_Dom and PJM_West) and IESO, as the case's
`pg_settings/model_definition.yml` aggregates them. Hydro-Québec is a zone with no demand in the case.

- ISO-NE: `isone.py` reads ISO-NE's yearly SMD hourly workbooks, 1 March 2003 to 2019. The load is the real-time
  demand of the eight load zones, which sum to the system sheet's demand in every year. From 1 June 2018 it includes
  the "grossed up demand response value" (the workbooks' Notes sheet), a level shift inside the training years. On
  each DST day the hour ending 2 matches no clock hour in spring and two in fall (in 2003-2015 it is 0 in spring and
  the sum of the two repeated hours in fall; from 2016 it is interpolated and averaged). The reader drops it; in fall
  the two clock hours it combined are interpolated. Annual demand peaks at 134.1 TWh in 2005 and falls to 117.3 TWh
  in 2019.
- IESO: `ieso.py` reads Ontario Demand from 1 May 2002 and the ten zones from 1 May 2003, both in Eastern Standard
  Time all year. Ontario Demand has no missing hours from May 2002 to 2019 and is 135.1 TWh in 2019. In 35 hours, all
  in 2016, every zone reads 0; 29 of them stay missing after interpolation. The zones' levels shift between Ottawa
  and East in 2013 and 2018, likely as load is reassigned between them.
- PJM: `pjm.py` reads PJM's hourly metered load (`hrl_load_metered`) from the Data Miner API, with the subscription
  key Vivek received on 2026-12-10. PJM's Data Miner API guide (version 15, 10 February 2026) says that "information
  and data contained in Data Miner is for internal use only and redistribution of information and or data contained
  in or derived from Data Miner is strictly prohibited without a PJM membership". Networks trained on PJM's load,
  and the series they predict, are derived from it, so without PJM's permission or a membership they cannot be
  archived with a paper. Zones joined PJM at different times (ComEd 1 May 2004; AEP and Dayton 1 October 2004;
  Duquesne 1 January 2005; Dominion 1 May 2005; ATSI 1 June 2011; DEOK 1 January 2012; EKPC 1 June 2013, per the
  Independent Market Monitor's 2019 State of the Market report, Appendix A), and in Data Miner each of these zones'
  data starts at midnight Eastern time on its date. PUDL's FERC Form 714 tables publish PJM's hourly total load from 2006, but not by zone.
- PJM, 2002-2019 data: the feed's zone labels change (the load area AE, zone AECO, is labeled AEP in 2002 and CNCT
  in 2003-2014; DPL is labeled CNCT in 2003-2014; JC, ME and PN, zones JCPL, METED and PENELEC, are labeled GPU
  through 2014), so `pjm.prepare` assigns rows to zones by load area. In each of the 157,757 hours with an RTO row,
  the zones' load areas and OVEC's add up to PJM's RTO total to within 4 MW; RTO has no row in 19 hours, all in
  2002-2009. APS reads 0 MW until 1 April 2002 and RECO until 1 March 2002, the dates PJM gives for their joining
  (PJM Load Forecast Report, January 2019), and ATSI reads 0 MW in its first hour (00:00 Eastern time on 1 June
  2011); `prepare` treats these hours as missing. In 2019 (UTC), RTO load is 787.2 TWh, of which 197.3 TWh is in
  PJM_East's zones, 589.5 TWh in PJM_Rest's and 0.4 TWh in OVEC, which is left out (its data start in December
  2018). The share of rows with `is_verified` false (the guide's "Company Verified" field) is under 2% in each year
  through 2015 and between 5.6% and 11.0% in 2016-2019.
- Temperature: each zone's temperature is the population-weighted mean of TGW's hourly 2 m temperature at the cells
  in `neighbor_weights.csv` (`weather.zone_temperature`). Vivek (2026-12-09) chose county populations as weights.
  Each US county's temperature is taken at the TGW cell nearest its 2010 center of population. ISO-NE defines its
  three Massachusetts zones by town, and no county list for them was found, so each Massachusetts county is
  assigned whole to one zone by the zones' names. PJM's transmission zones take the counties EIA-861 lists for
  their distribution utilities; a county listed by two to four zones is assumed to have its people split evenly
  among them. Ontario takes GeoNames' places of more than 15,000 people, since Statistics Canada's site returned a
  security-check page to scripted downloads. `scripts/make_neighbor_weights.py` gives the rules.
- Vivek (2026-12-09) also decided that IESO is one zone, so its load is Ontario Demand, and that PJM_Rest takes day
  of week and holidays in Eastern time, like the other neighbors, although ComEd is in Central time.

## Open items

1. EV load. As of 2026-12-08, Vivek is checking on an existing EV model. `ev.py` is a placeholder, and runs keep their
   own `load_ev` files.
2. Levels. As of 2026-12-09, the `calibrate` command has not been run, and no level has been chosen for a run. Vivek
   (2026-12-09) named two ways to set them. The current one varies the EV and HVAC levels, set in `load_scaling`,
   until a portfolio just meets the reliability standard. The other matches GenX's electrification, which needs
   targets: the EFS added energy for residential and commercial heating and cooling in New York as a whole (not by
   zone, since GenX's zonal demand follows population), from the PowerGenome inputs of the v15 Current Policy case,
   calibrated in the 2012 weather year. The EFS subsector data would also show which end uses make up the 27 TWh of
   GenX's added demand that has no heating slope.
3. Water heating is not modeled. ResStock upgrade 11 (heat pump with electric backup, light-touch envelope and full
   appliance electrification with efficiency) reports the hot-water electricity change as its own column, and could
   supply a third component with its own level.
4. One network for every zone. All zones of a sector share one network and differ only by their scale and
   temperature, so zone J's buildings respond to temperature like New York's building stock as a whole. The ComStock
   upgrade 32 network gives zone J 12.5% of the annual increase in 2018 when trained on airport temperatures and
   19.1% when trained on TGW, against NREL's 24.6%. NREL publishes each sample building's
   15-minute series (`timeseries_individual_buildings/by_state/upgrade=<n>/state=NY/`, about 3 MB a building), from
   which a target for each zone could be built and the zone added to the networks' inputs.
5. Releasing the networks trained on TGW. All four networks were trained on Hopper (2026-12-09) with
   `scripts/hopper/prepare.sh` and `scripts/hopper/train_tgw.sbatch`, on acorn-julia's
   `zonal_T2C_historical_1980_2019.csv`. The model files are not committed, and where to archive them has not been
   decided.
6. NREL releases. OEDI's READMEs mark both training releases superseded: ResStock 2024 release 2 by
   `2025/resstock_amy2018_release_1` and ComStock 2024 release 1 by `2024/comstock_amy2018_release_2` (read
   2026-12-08). Whether to retrain on them is open.
7. Distributed solar. NYISO's historical load is metered at the transmission level, so it is likely net of
   behind-the-meter solar installed by 2019 (not yet checked against a NYISO source). sienna_ny also subtracts its
   distributed solar from load (`FULL_SIMULATION.jl`), so some of that solar may be counted twice.
8. Neighbor load models. Vivek decided on 2026-12-10:
   - One baseline network per GenX zone. The network drops any hour in which one of its zones is missing, so each
     trains on the full calendar years in which all its zones have load: NENG_Rest 2004-2019, IESO 2003-2019,
     PJM_East 2003-2019 (RECO starts in March 2002) and PJM_Rest 2014-2019 (EKPC starts in June 2013). In Eastern
     time, the first full year of each PJM zone's data is 2002 for METED, PENELEC, PPL and every PJM_East zone but
     RECO; 2003 for RECO and APS; 2005 for AEP, COMED, DAY and DUQ; 2006 for DOM; 2012 for ATSI and DEOK; and 2014
     for EKPC.
   - Gap filling stays as it is: among the neighbors, pandas' partial filling of a gap longer than 3 hours touches
     only 3 hours (RECO, 27 March 2002), all before PJM_East's training years. Rows with `is_verified` false are used
     as they are.
   - PJM's data: while the work is internal, the PJM networks train on Data Miner's load, and only the code would be
     archived. That is not enough: the simulations could not be rerun from the archive, and the trained networks are
     meant to be shared. Vivek is asking PJM whether the trained PJM networks may be shared, with collaborators and in
     public repositories and archives, and whether the series they predict and the paper's figures may be published.
     Until PJM answers, the PJM networks and series stay within the lab. The guide (p. 5) says that publishing the
     data or making derivatives of it needs a PJM membership, an Associate Membership at least, and gives
     accountmanager@pjm.com for non-member access. Vivek ruled out a membership, whose fee recurs every year. A
     synthetic series fitted to PJM's load would itself be derived from Data Miner.

     If PJM will not allow sharing without a membership, the PJM networks are retrained on public data. EIA-930's
     PJM subregions are the same 20 transmission zones (codes AE, AEP, AP, ATSI, BC, CE, DAY, DEOK, DOM, DPL, DUQ,
     EKPC, JC, ME, PE, PEP, PL, PN, PS and RECO in EIA930_Reference_Tables.xlsx), but their hourly demand starts on
     1 July 2018, only 18 months before TGW's historical run ends. Two options:
     - One network for PJM's total load, trained on TGW for 2014-2019, the years PJM_Rest already uses, with the
       total from FERC Form 714 (EIA-930's PJM total starts in July 2015). EIA-930's subregions then split it into PJM_East and PJM_Rest. This
       keeps TGW for training, but both parts get the same temperature response.
     - PJM_East and PJM_Rest networks trained on EIA-930's subregions from July 2018 to the present, with a
       reanalysis temperature such as ERA5, and TGW bias-corrected to that reanalysis before it drives them. This
       keeps the two regions apart, but unlike the NY networks it does not train on TGW.

     While the work is internal, either option can be compared with the networks trained on Data Miner's zones.
