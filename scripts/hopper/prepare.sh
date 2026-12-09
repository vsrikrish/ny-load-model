#!/bin/bash
# Set up a Hopper clone of ny-load-model for train_tgw.sbatch: install the environment and download the training
# data. Run once on the login node, from the repository root (it downloads but does not train):
#   bash scripts/hopper/prepare.sh
#
# Downloads NYISO's hourly zonal load for 2002-2019 (data/nyiso) and NREL's hourly NYISO aggregates for ResStock
# upgrade 1 and ComStock upgrades 32 and 31 (data/nrel, about 1.1 GB), then checks that acorn-julia's TGW zonal
# temperature can be read. Files already downloaded are skipped, so the script can be rerun after a failure.
# Environment: TEMPERATURE (default: the copy of acorn-julia's file in the lab's shared directory).
set -euo pipefail

TEMPERATURE="${TEMPERATURE:-/home/shared/vs498_0001/david-acorn-julia-repo/data/climate/tgw/zonal_T2C_historical_1980_2019.csv}"

if ! command -v uv >/dev/null; then
    echo "uv is not on PATH; install it with: curl -LsSf https://astral.sh/uv/install.sh | sh" >&2
    exit 1
fi
uv sync --extra parquet
mkdir -p data/nyiso data/nrel logs models/tgw

if [[ ! -f data/nyiso/load_2002_2019.parquet ]]; then
    .venv/bin/ny-load-model download-nyiso --years 2002-2019 --zip-dir data/nyiso/zips \
        --out data/nyiso/load_2002_2019.parquet
fi
for package in resstock:1 comstock:32 comstock:31; do
    .venv/bin/ny-load-model download-stock --stock "${package%%:*}" --upgrade "${package##*:}" --cache-dir data/nrel
done

if [[ ! -r "$TEMPERATURE" ]]; then
    echo "cannot read $TEMPERATURE" >&2
    echo "Find acorn-julia's zonal_T2C_historical_1980_2019.csv (written by its 01_baseline notebook) and rerun" >&2
    echo "with TEMPERATURE=<path>." >&2
    exit 1
fi
echo "temperature: $TEMPERATURE ($(du -h "$TEMPERATURE" | cut -f1)); first lines:"
head -3 "$TEMPERATURE"
echo "ready: sbatch scripts/hopper/train_tgw.sbatch"
