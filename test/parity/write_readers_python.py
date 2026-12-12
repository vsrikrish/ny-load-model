"""Reference tables from the Python load readers for the Julia port's parity check (compare_readers.jl).

Usage, from the repository root:
    uv run python test/parity/write_readers_python.py <raw data directory> <output directory> [sources...]
The raw data directory holds one folder per source (nyiso, isone, ieso, ferc714, pjm), each the folder given to that
source's download command as --zip-dir or --raw-dir. Without sources, the script writes all five. The pjm table is made
from Data Miner data and must not leave the lab, nor may the shape this script prints for it.
"""
import sys
from pathlib import Path

from ny_load_model import ferc714, ieso, isone, nyiso, pjm

raw, out = Path(sys.argv[1]), Path(sys.argv[2])
sources = sys.argv[3:] or ["nyiso", "isone", "ieso", "ferc714", "pjm"]
out.mkdir(parents=True, exist_ok=True)
tables = {
    "nyiso": lambda: {"nyiso": nyiso.prepare(raw / "nyiso", 2002, 2019)},
    "isone": lambda: {"isone": isone.prepare(raw / "isone", 2017, 2019)},       # the .xlsx years
    "ieso": lambda: {"ieso_ontario": ieso.prepare(raw / "ieso", 2002, 2019),
                     "ieso_zonal": ieso.prepare(raw / "ieso", 2003, 2019, "zonal")},
    "ferc714": lambda: {"ferc714": ferc714.prepare(raw / "ferc714", 2006, 2019)},
    "pjm": lambda: {"pjm": pjm.prepare(raw / "pjm", 2002, 2019)},
}
for s in sources:
    for name, df in tables[s]().items():
        df.reset_index().to_parquet(out / f"{name}.parquet")
        print(name, df.shape)
