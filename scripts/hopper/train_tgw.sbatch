#!/bin/bash
# Train the baseline and building networks on TGW zonal temperature, after scripts/hopper/prepare.sh.
# Submit from the repository root on Hopper:
#   sbatch scripts/hopper/train_tgw.sbatch
#
# Writes to models/tgw/ (OUT):
#   temperature.parquet          acorn-julia's zonal temperature as a wide UTC table (A-K), 1980-2019
#   baseline.pkl                 baseline network, NYISO load 2002-2019
#   resstock_up01.pkl            residential network, ResStock upgrade 1
#   comstock_up32.pkl            commercial network, ComStock upgrade 32
#   comstock_up31.pkl            commercial network, ComStock upgrade 31
#   (each .pkl with a .json sidecar)
#   holdout_<year>.txt           scores of a baseline trained without HOLDOUT (3 seeds, smoke_baseline.py),
#                                on HOLDOUT's observed load
#   check.csv, check.txt         annual TWh and peak MW of each network in every TGW weather year
# Environment: TEMPERATURE (as in prepare.sh), SEEDS (training seeds per network, default 3), HOLDOUT (default 2016),
# YEARS (baseline training years, default 2002-2019), LOAD and OUT (default data/nyiso/load_2002_2019.parquet and
# models/tgw).
#SBATCH --job-name=ny-load-tgw
#SBATCH --partition=normal
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=8
#SBATCH --mem=24G
#SBATCH --time=02:00:00
#SBATCH --output=logs/%x_%j.out
set -euo pipefail

TEMPERATURE="${TEMPERATURE:-/home/shared/vs498_0001/david-acorn-julia-repo/data/climate/tgw/zonal_T2C_historical_1980_2019.csv}"
SEEDS="${SEEDS:-3}"
HOLDOUT="${HOLDOUT:-2016}"
YEARS="${YEARS:-2002-2019}"
OUT="${OUT:-models/tgw}"
LOAD="${LOAD:-data/nyiso/load_2002_2019.parquet}"
T="$OUT/temperature.parquet"
CLI=.venv/bin/ny-load-model
PY=.venv/bin/python

# SLURM counts each physical core as two CPUs on Hopper, so run one thread per core.
THREADS=$(( ${SLURM_CPUS_PER_TASK:-2} / 2 ))
export OMP_NUM_THREADS=$THREADS OPENBLAS_NUM_THREADS=$THREADS MKL_NUM_THREADS=$THREADS
mkdir -p "$OUT"
echo "$(date '+%F %T') ny-load-model $(git rev-parse --short HEAD), $THREADS threads, $SEEDS seeds"

step() {
    local name=$1
    shift
    local start=$SECONDS
    echo "$(date '+%F %T') $name"
    "$@"
    echo "$(date '+%F %T') $name: $(( SECONDS - start )) s"
}

step "temperature" "$PY" -c "
import sys
from ny_load_model.weather import read_zonal_temperature
t = read_zonal_temperature(sys.argv[1])
t.to_parquet(sys.argv[2])
print(f'{t.index.min()} to {t.index.max()}, {len(t):,} hours, missing values: {int(t.isna().sum().sum())}')
print(t.groupby(t.index.year).mean().reindex([1983, 2018]).round(2).to_string())
" "$TEMPERATURE" "$T"

step "baseline" "$CLI" train-baseline --load "$LOAD" --temperature "$T" --years "$YEARS" --seeds "$SEEDS" \
    --out "$OUT/baseline.pkl"

# The holdout check needs load.parquet and temp.parquet in one directory.
HOLD_DIR="$OUT/holdout_inputs"
mkdir -p "$HOLD_DIR"
ln -sf "$(realpath "$LOAD")" "$HOLD_DIR/load.parquet"
ln -sf "$(realpath "$T")" "$HOLD_DIR/temp.parquet"
step "baseline without $HOLDOUT" "$PY" scripts/smoke_baseline.py "$HOLD_DIR" "$HOLDOUT" | tee "$OUT/holdout_$HOLDOUT.txt"

for spec in "resstock 1 resstock_up01" "comstock 32 comstock_up32" "comstock 31 comstock_up31"; do
    set -- $spec
    step "$3" "$CLI" train-buildings --stock "$1" --upgrade "$2" --cache-dir data/nrel --temperature "$T" \
        --seeds "$SEEDS" --out "$OUT/$3.pkl"
done

step "check" "$PY" scripts/hopper/check_tgw.py "$OUT" | tee "$OUT/check.txt"
echo "$(date '+%F %T') done"
