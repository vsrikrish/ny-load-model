# Package data

| File | Source | Used for |
|---|---|---|
| `npcc_new.csv` | acorn-julia `data/grid/npcc_new.csv` (srikrishnan-lab/acorn-julia, commit 5276057, June 2025), from the NPCC 2019 network of the lab's NYgrid model | baseline bus shares (`sumLoadP0` by bus within each zone) |
| `county_buses.csv` | `scripts/make_county_buses.py`, from acorn-julia's `npcc_new.csv`, `data/grid/gis/Bus_clean.shp` and `data/nys/gis/cb_2018_us_county_5m.shp` (2018 Census county boundaries) at commit 5276057, following its `assign_loads_to_bus` | which buses each county's building load goes to |
| `county_increase.csv` | `scripts/make_county_increase.py`, from NREL's per-building annual results for New York (`metadata_and_annual_results/by_state/state=NY/parquet/`) of ResStock 2024 release 2 (upgrade 1) and ComStock 2024 release 1 (upgrades 32 and 31, and the baseline, whose monthly consumption gives the winter increase), downloaded from OEDI on 2026-12-09 | the electricity each upgrade adds in each county (MWh, 2018 weather): the zone shares, each zone's 2018 total and the bus participation factors of the residential and commercial components |
| `neighbor_weights.csv` | `scripts/make_neighbor_weights.py`, from the Census Bureau's 2010 centers of population by county (`CenPop2010_Mean_CO.txt`), EIA-861's 2019 service territories (`Service_Territory_2019.xlsx`), GeoNames' `cities15000.txt` (CC BY 4.0, https://www.geonames.org/), all downloaded 2026-12-09, and the TGW grid's coordinates, printed by CDO (Climate Data Operators) from the first time step of the first weekly file of TGW's historical experiment (from 1980-01-01) | the population weights of the neighbors' zone temperatures: 894 rows (counties in ISO-NE's 8 load zones and 20 of PJM's transmission zones, all but OVEC, and 82 Ontario places) in 29 zones, each with its nearest TGW cell (1-based `x` = WRF `west_east`, `y` = `south_north`; 692 distinct cells, all within 8.3 km) and the distance to the cell's center. `scripts/hopper/extract_tgw_cells.py` extracts every distinct cell; `weather.zone_temperature` averages them |

Bus numbers are the NYgrid bus indices (`busIdx`), which sienna_ny uses as `bus_id`.

Until 2026-12-09 the package shipped sienna_ny's `runs/test_run/config/load/load_resstock_config.csv` and
`load_comstock_config.csv` (britols/sienna_ny, first commit ca57c78) for the building components instead. They are
attributed to acorn-julia's `assign_loads_to_bus`, but its current method applied to NREL's 2024 files does not
reproduce them (`docs/design.md`, "Zone shares of the building load").
