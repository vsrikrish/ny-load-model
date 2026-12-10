#!/bin/bash
# Set up a Hopper clone of ny-load-model: install the environment, which train_tgw.sbatch and extract_tgw_cells.sbatch
# use, and download the data that train_tgw.sbatch trains on. Run once on the login node, from the repository root
# (it downloads but does not train):
#   bash scripts/hopper/prepare.sh <zonal temperature CSV>
# where the CSV is acorn-julia's zonal_T2C_historical_1980_2019.csv (written by its 01_baseline notebook).
#
# Checks that the temperature file can be read, then downloads NYISO's hourly zonal load for 2002-2019 (data/nyiso)
# and NREL's hourly NYISO aggregates for ResStock upgrade 1 and ComStock upgrades 32 and 31 (data/nrel, about
# 1.1 GB). Files already downloaded are skipped, so the script can be rerun after a failure.
set -euo pipefail

TEMPERATURE="${1:?usage: bash scripts/hopper/prepare.sh <zonal temperature CSV>}"
if [[ ! -r "$TEMPERATURE" ]]; then
    echo "cannot read $TEMPERATURE" >&2
    exit 1
fi
echo "temperature: $TEMPERATURE ($(du -h "$TEMPERATURE" | cut -f1)); first lines:"
head -3 "$TEMPERATURE"

if ! command -v uv >/dev/null; then
    echo "uv is not on PATH; install it with: curl -LsSf https://astral.sh/uv/install.sh | sh" >&2
    exit 1
fi
uv sync --extra parquet --extra tgw
mkdir -p data/nyiso data/nrel logs models/tgw

if [[ ! -f data/nyiso/load_2002_2019.parquet ]]; then
    .venv/bin/ny-load-model download-nyiso --years 2002-2019 --zip-dir data/nyiso/zips \
        --out data/nyiso/load_2002_2019.parquet
fi
for package in resstock:1 comstock:32 comstock:31; do
    .venv/bin/ny-load-model download-stock --stock "${package%%:*}" --upgrade "${package##*:}" --cache-dir data/nrel
done
echo "ready: sbatch scripts/hopper/train_tgw.sbatch $TEMPERATURE"
echo "   or: sbatch scripts/hopper/extract_tgw_cells.sbatch <TGW directory>"
