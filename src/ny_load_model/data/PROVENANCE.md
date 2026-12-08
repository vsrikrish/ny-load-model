# Package data

| File | Source | Used for |
|---|---|---|
| `npcc_new.csv` | acorn-julia `data/grid/npcc_new.csv` (srikrishnan-lab/acorn-julia, commit 5276057, June 2025), from the NPCC 2019 network of the lab's NYgrid model | baseline bus shares (`sumLoadP0` by bus within each zone) |
| `load_resstock_config.csv` | sienna_ny `runs/test_run/config/load/load_resstock_config.csv` (britols/sienna_ny, first commit ca57c78), made by acorn-julia's `assign_loads_to_bus` for ResStock | residential zone shares (`total_zonal`) and bus participation factors |
| `load_comstock_config.csv` | sienna_ny `runs/test_run/config/load/load_comstock_config.csv` (same commit), made by acorn-julia's `assign_loads_to_bus` for ComStock | commercial zone shares and bus participation factors |

Bus numbers are the NYgrid bus indices (`busIdx`), which sienna_ny uses as `bus_id`.
