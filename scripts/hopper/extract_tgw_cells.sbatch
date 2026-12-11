#!/bin/bash
# Hourly 2 m air temperature at the TGW cells in src/ny_load_model/data/neighbor_weights.csv (those nearest the
# centers of population of the neighboring regions' counties, and Ontario's places), one array task per TGW
# experiment.
# After scripts/hopper/prepare.sh (or `uv sync --extra parquet --extra tgw` on the login node), submit from the
# repository root on Hopper:
#   mkdir -p logs
#   sbatch scripts/hopper/extract_tgw_cells.sbatch <TGW directory>               all nine experiments
#   sbatch --array=0 scripts/hopper/extract_tgw_cells.sbatch <TGW directory>     historical only
# <TGW directory> holds one folder per experiment (historical_1980_2019, rcp45cooler_2020_2059, ...).
#
# Writes data/neighbors/tgw/T2_cells_<experiment>.parquet: one column per distinct cell of the table, degrees C, UTC
# hours. Then writes data/neighbors/tgw/T2_zones_<experiment>.parquet: each zone's population-weighted temperature
# (`ny-load-model neighbor-temperature`), one column per zone of the table; these are the small files to copy back.
# Each task runs on one core (two SLURM CPUs on Hopper); at most four run at once (%4), to limit simultaneous reads
# of the shared TGW files.
#SBATCH --job-name=tgw-cells
#SBATCH --partition=normal
#SBATCH --array=0-8%4
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=2
#SBATCH --mem=12G
#SBATCH --time=08:00:00
#SBATCH --output=logs/%x_%A_%a.out
set -euo pipefail

TGW="${1:?usage: sbatch scripts/hopper/extract_tgw_cells.sbatch <TGW directory>}"
EXPERIMENTS=(
    historical_1980_2019
    rcp45cooler_2020_2059 rcp45cooler_2060_2099 rcp45hotter_2020_2059 rcp45hotter_2060_2099
    rcp85cooler_2020_2059 rcp85cooler_2060_2099 rcp85hotter_2020_2059 rcp85hotter_2060_2099
)
EXPERIMENT="${EXPERIMENTS[${SLURM_ARRAY_TASK_ID:-0}]}"

.venv/bin/python scripts/hopper/extract_tgw_cells.py \
    "$TGW" "$EXPERIMENT" src/ny_load_model/data/neighbor_weights.csv \
    "data/neighbors/tgw/T2_cells_${EXPERIMENT}.parquet"
.venv/bin/ny-load-model neighbor-temperature \
    --cells "data/neighbors/tgw/T2_cells_${EXPERIMENT}.parquet" \
    --out "data/neighbors/tgw/T2_zones_${EXPERIMENT}.parquet"
