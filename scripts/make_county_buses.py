"""Write src/ny_load_model/data/county_buses.csv: which buses each New York county's building load goes to.

Usage (geopandas is needed only here):
    uv run --with geopandas python scripts/make_county_buses.py <acorn-julia checkout>

The mapping is acorn-julia's `assign_loads_to_bus` (src/python/building_elec_model.py, commit 5276057):
- candidate buses are those with load in NPCC's 2019 network (npcc_new.csv, sumLoadP0 > 0), plus every bus of a zone
  whose buses all have zero load;
- a county with candidate buses inside it splits its load evenly over them (bus locations from Bus_clean.shp, county
  boundaries from the 2018 Census file cb_2018_us_county_5m.shp);
- a county with none gives all its load to the nearest candidate bus.

Columns: county (Census NAME), bus_id, zone, weight (the county's share going to that bus; sums to 1 per county).
"""
import sys
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd

acorn = Path(sys.argv[1])
out = Path(__file__).resolve().parents[1] / "src/ny_load_model/data/county_buses.csv"

npcc = pd.read_csv(acorn / "data/grid/npcc_new.csv")
zone_of = npcc.set_index("busIdx")["zoneID"]
candidates = npcc.query("sumLoadP0 > 0.")["busIdx"].to_numpy()
zone_load = npcc.groupby("zoneID")["sumLoadP0"].sum()
candidates = np.append(candidates, npcc[npcc["zoneID"].isin(zone_load[zone_load == 0].index)]["busIdx"].to_numpy())

counties = gpd.read_file(acorn / "data/nys/gis/cb_2018_us_county_5m.shp").query("STATEFP == '36'")
bus = gpd.read_file(acorn / "data/grid/gis/Bus_clean.shp")
bus = bus[bus["bus_id"].isin(candidates)][["bus_id", "geometry"]].to_crs(counties.crs)

inside = gpd.sjoin(bus, counties[["NAME", "geometry"]], how="inner", predicate="within")
inside["weight"] = 1.0 / inside.groupby("NAME")["NAME"].transform("count")
no_bus = counties[~counties["NAME"].isin(inside["NAME"])][["NAME", "geometry"]]
# nearest in the counties' geographic coordinates, as acorn-julia (geopandas warns that this is not a projected CRS)
nearest = gpd.sjoin_nearest(no_bus, bus)
nearest["weight"] = 1.0

table = pd.concat([inside[["NAME", "bus_id", "weight"]], nearest[["NAME", "bus_id", "weight"]]], ignore_index=True)
table = table.rename(columns={"NAME": "county"})
table["bus_id"] = table["bus_id"].astype(int)
table["zone"] = table["bus_id"].map(zone_of)
table = table[["county", "bus_id", "zone", "weight"]].sort_values(["county", "bus_id"]).reset_index(drop=True)
if table["zone"].isna().any() or not np.allclose(table.groupby("county")["weight"].sum(), 1.0):
    raise SystemExit("unmapped bus or weights not summing to 1")
if table["county"].nunique() != len(counties):
    raise SystemExit(f"{len(counties) - table['county'].nunique()} counties have no bus")
table.to_csv(out, index=False, float_format="%.6g")
print(f"wrote {out}: {table['county'].nunique()} counties, {table['bus_id'].nunique()} buses; counties split across "
      f"zones: {sorted(table.groupby('county')['zone'].nunique().loc[lambda s: s > 1].index)}")
