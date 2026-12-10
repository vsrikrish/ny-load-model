"""Population weights for the neighbors' zone temperatures, one row per county or place with the TGW grid cell
nearest it (src/ny_load_model/data/neighbor_weights.csv).

Usage: python scripts/make_neighbor_weights.py <CenPop2010_Mean_CO.txt> <Service_Territory_2019.xlsx> \\
    <cities15000.txt> <TGW grid table> <out CSV>

<CenPop2010_Mean_CO.txt>: the Census Bureau's 2010 centers of population by county
(https://www2.census.gov/geo/docs/reference/cenpop2010/county/CenPop2010_Mean_CO.txt).
<Service_Territory_2019.xlsx>: the counties each utility serves, from EIA-861 for 2019
(https://www.eia.gov/electricity/data/eia861/archive/zip/f8612019.zip).
<cities15000.txt>: GeoNames' table of cities of more than 15,000 people, and capitals
(https://download.geonames.org/export/dump/cities15000.zip, CC BY 4.0).
<TGW grid table>: the grid's 1-based indices and coordinates, printed on Hopper by CDO (Climate Data Operators) from
any TGW file, e.g.
    module load cdo/2.0.0
    cdo -s -outputtab,xind,yind,lat,lon -seltimestep,1 -selname,T2 <TGW file> > tgw_grid.txt
x is WRF's west_east index and y its south_north index.

Each row is a county (in the US) or a place (in Ontario) in one load zone, with its weight in that zone's temperature
and the TGW cell nearest its center of population (a county) or its GeoNames coordinates (a place). A zone's
temperature is the weighted mean over its rows of their
cells' temperatures (ny_load_model.weather.zone_temperature).

- ISO-NE (NENG_Rest): every county in the six New England states. Maine, New Hampshire, Vermont, Connecticut and
  Rhode Island are one load zone each. ISO-NE defines Massachusetts' three zones by town, and no county list for
  them was found, so each Massachusetts county is assigned whole to one zone by the zones' names, an approximation:
  NEMA (northeast Massachusetts and Boston) = Essex, Middlesex, Norfolk and Suffolk; SEMA = Barnstable, Bristol,
  Dukes, Nantucket and Plymouth; WCMA = Berkshire, Franklin, Hampden, Hampshire and Worcester. Weight: county
  population.
- PJM (PJM_East, PJM_Rest): each transmission zone's counties are those EIA-861 lists for its distribution utilities
  (UTILITIES; EKPC's are its member cooperatives) in the states of STATE_FIPS, which drops Penelec's two New York
  counties. Weight: county population divided by the number of zones that list the county; a county listed by two
  to four zones is assumed to have its people split evenly among them. OVEC is left out: it has been a PJM zone only
  since December 2018, and EIA-861 lists one county for it (Pike, Ohio).
- IESO: one zone, Ontario. Statistics Canada's site returned a security-check page instead of its block-level
  populations when downloaded by script, so the weights are GeoNames' populated places in Ontario, less three kinds
  of entry that would count people twice: sections of populated places (feature code PPLX) and populated localities
  (PPLL); places that share a census subdivision (GeoNames' admin3) with a larger place, such as Ottawa's former
  municipalities, Thornhill (coded to Markham) and Bolton (in Caledon); and places in Toronto's census division
  (3520), such as Etobicoke, which GeoNames lists beside Toronto with codes of their own (Toronto has none). Weight:
  place population.

Columns: genx_zone, zone, unit (county FIPS code, or GeoNames id), name, state (postal code, or ON), population,
weight, lat, lon (center of population, or place), x, y, cell_km (distance to the cell's center, km).
"""
import re
import sys

import numpy as np
import pandas as pd

GEONAMES_COLUMNS = ["geonameid", "name", "asciiname", "alternatenames", "lat", "lon", "fclass", "fcode", "country",
                    "cc2", "admin1", "admin2", "admin3", "admin4", "population", "elevation", "dem", "timezone",
                    "modified"]
EARTH_KM = 6371.0

NEW_ENGLAND = ["ME", "NH", "VT", "CT", "RI"]               # one load zone each, named for the state
MASSACHUSETTS = {
    "NEMA": ["Essex", "Middlesex", "Norfolk", "Suffolk"],
    "SEMA": ["Barnstable", "Bristol", "Dukes", "Nantucket", "Plymouth"],
    "WCMA": ["Berkshire", "Franklin", "Hampden", "Hampshire", "Worcester"],
}
STATE_FIPS = {"09": "CT", "10": "DE", "11": "DC", "17": "IL", "18": "IN", "21": "KY", "23": "ME", "24": "MD",
              "25": "MA", "26": "MI", "33": "NH", "34": "NJ", "37": "NC", "39": "OH", "42": "PA", "44": "RI",
              "47": "TN", "50": "VT", "51": "VA", "54": "WV"}

# PJM transmission zone -> (GenX zone, EIA-861 utility numbers of its distribution utilities). The zones are grouped
# into the GenX zones' IPM regions by the regions' names (EPA's Platform v6 documentation, Table 3-1, names the
# regions but not their zones): PJM_East = EMAC (AECO, DPL, JCPL, PECO, PSEG, RECO) + SMAC (BGE, PEPCO); PJM_Rest =
# PENE (PENELEC), WMAC (METED, PPL), ATSI, AP (APS), COMD (COMED), Dom (DOM) and West (AEP, DAY, DEOK, DUQ, EKPC).
EKPC_MEMBERS = [1708, 1886, 3687, 4622, 6194, 6442, 7558, 9292, 9575, 11011, 13651, 14251, 16587, 17044, 17564,
                18498]
UTILITIES = {
    "AECO": ("PJM_East", [963]),
    "BGE": ("PJM_East", [1167]),
    "DPL": ("PJM_East", [5027]),
    "JCPL": ("PJM_East", [9726]),
    "PECO": ("PJM_East", [14940]),
    "PEPCO": ("PJM_East", [15270]),
    "PSEG": ("PJM_East", [15477]),
    "RECO": ("PJM_East", [16213]),
    "METED": ("PJM_Rest", [12390]),
    "PENELEC": ("PJM_Rest", [14711]),
    "PPL": ("PJM_Rest", [14715]),
    "ATSI": ("PJM_Rest", [13998, 3755, 18997, 14716]),          # Ohio Edison, CEI, Toledo Edison, Penn Power
    "APS": ("PJM_Rest", [12796, 15263, 20387]),                 # Mon Power, Potomac Edison, West Penn Power
    "COMED": ("PJM_Rest", [4110]),
    "DOM": ("PJM_Rest", [19876]),
    "AEP": ("PJM_Rest", [733, 9324, 22053, 14006, 10331, 20521]),  # Appalachian, I&M, Kentucky, Ohio, Kingsport, Wheeling
    "DAY": ("PJM_Rest", [4922]),
    "DEOK": ("PJM_Rest", [3542, 19446]),
    "DUQ": ("PJM_Rest", [5487]),
    "EKPC": ("PJM_Rest", EKPC_MEMBERS),
}
TORONTO_CD = "3520"
COLUMNS = ["genx_zone", "zone", "unit", "name", "state", "population", "weight", "lat", "lon", "x", "y", "cell_km"]


def read_geonames(path) -> pd.DataFrame:
    return pd.read_csv(path, sep="\t", names=GEONAMES_COLUMNS, dtype={"admin1": str, "admin2": str},
                       keep_default_na=False, quoting=3)


def read_grid(path) -> pd.DataFrame:
    return pd.read_csv(path, sep=r"\s+", comment="#", names=["x", "y", "lat", "lon"])


def read_counties(path) -> pd.DataFrame:
    """Census 2010 centers of population for the counties of STATE_FIPS's states."""
    c = pd.read_csv(path, dtype={"STATEFP": str, "COUNTYFP": str}, encoding="latin-1")
    c = c[c["STATEFP"].isin(STATE_FIPS)]
    return pd.DataFrame({"unit": c["STATEFP"] + c["COUNTYFP"], "name": c["COUNAME"],
                         "state": c["STATEFP"].map(STATE_FIPS), "population": c["POPULATION"].astype(int),
                         "lat": c["LATITUDE"].astype(float), "lon": c["LONGITUDE"].astype(float),
                         "city": c["COUNTYFP"].astype(int) >= 500}).reset_index(drop=True)


def _key(name) -> str:
    return re.sub(r"[^a-z]", "", str(name).lower().replace("saint", "st"))


def match_county(counties: pd.DataFrame, state: str, name: str):
    """FIPS code of the county EIA-861 names, or None unless exactly one county or city matches. A county of that
    name is preferred; "X City" otherwise means the independent city X (FIPS 500 and up), which the Census lists under
    its name alone."""
    s = counties[counties["state"] == state]
    keys = s["name"].map(_key)
    hit = s[(keys == _key(name)) & ~s["city"]]
    if len(hit) == 0 and str(name).lower().endswith(" city"):
        hit = s[(keys == _key(name[:-5])) & s["city"]]
    if len(hit) == 0:
        hit = s[keys == _key(name)]
    return hit["unit"].iloc[0] if len(hit) == 1 else None


def new_england(counties: pd.DataFrame) -> pd.DataFrame:
    ne = counties[counties["state"].isin(NEW_ENGLAND + ["MA"])].copy()
    ma = {name: zone for zone, names in MASSACHUSETTS.items() for name in names}
    ne["zone"] = ne["state"].where(ne["state"] != "MA", ne["name"].map(ma))
    if ne["zone"].isna().any():
        raise ValueError(f"Massachusetts counties with no zone: {ne.loc[ne['zone'].isna(), 'name'].tolist()}")
    return ne.assign(genx_zone="NENG_Rest", weight=ne["population"].astype(float))


def pjm(counties: pd.DataFrame, territory: pd.DataFrame) -> pd.DataFrame:
    rows, unmatched = [], set()
    for zone, (genx_zone, utilities) in UTILITIES.items():
        t = territory[territory["Utility Number"].isin(utilities) & territory["State"].isin(STATE_FIPS.values())]
        missing = set(utilities) - set(t["Utility Number"])
        if missing:
            raise ValueError(f"{zone}: utilities {sorted(missing)} serve no county in EIA-861's table")
        units = set()
        for state, name in t[["State", "County"]].drop_duplicates().itertuples(index=False):
            unit = match_county(counties, state, name)
            if unit is None:
                unmatched.add((zone, state, name))
            else:
                units.add(unit)
        rows += [{"genx_zone": genx_zone, "zone": zone, "unit": unit} for unit in sorted(units)]
    if unmatched:
        raise ValueError(f"EIA-861 counties not matched to the Census: {sorted(unmatched)}")
    z = pd.DataFrame(rows).merge(counties, on="unit")
    shared = z.groupby("unit")["zone"].transform("size")
    return z.assign(weight=z["population"] / shared)


def ontario(geonames: pd.DataFrame) -> pd.DataFrame:
    on = geonames[(geonames["country"] == "CA") & (geonames["admin1"] == "08") & (geonames["fclass"] == "P")
                  & ~geonames["fcode"].isin(["PPLX", "PPLL"]) & (geonames["admin2"] != TORONTO_CD)]
    coded = on["admin3"] != ""
    largest = on[coded].sort_values("population").groupby(["admin2", "admin3"]).tail(1)
    on = pd.concat([on[~coded], largest])
    return pd.DataFrame({"genx_zone": "IESO", "zone": "ON", "unit": on["geonameid"].astype(str),
                         "name": on["asciiname"], "state": "ON", "population": on["population"].astype(int),
                         "weight": on["population"].astype(float), "lat": on["lat"], "lon": on["lon"]})


def nearest_cells(lat, lon, grid: pd.DataFrame):
    """Row position in grid of the cell nearest each point, and the great-circle distance to it (km)."""
    glat, glon = np.radians(grid["lat"].to_numpy()), np.radians(grid["lon"].to_numpy())
    idx, dist = [], []
    for la, lo in zip(np.radians(lat), np.radians(lon)):
        h = np.sin((glat - la) / 2) ** 2 + np.cos(la) * np.cos(glat) * np.sin((glon - lo) / 2) ** 2
        d = 2 * EARTH_KM * np.arcsin(np.sqrt(h))
        k = int(np.argmin(d))
        idx.append(k)
        dist.append(float(d[k]))
    return np.array(idx), np.array(dist)


def neighbor_weights(counties, territory, geonames, grid) -> pd.DataFrame:
    w = pd.concat([new_england(counties), pjm(counties, territory), ontario(geonames)], ignore_index=True)
    idx, dist = nearest_cells(w["lat"].to_numpy(), w["lon"].to_numpy(), grid)
    w["x"] = grid["x"].to_numpy()[idx]
    w["y"] = grid["y"].to_numpy()[idx]
    w["cell_km"] = np.round(dist, 2)
    return w[COLUMNS].sort_values(["genx_zone", "zone", "unit"]).reset_index(drop=True)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 5:
        raise SystemExit(__doc__)
    territory = pd.read_excel(argv[1], sheet_name="Counties_States")
    w = neighbor_weights(read_counties(argv[0]), territory, read_geonames(argv[2]), read_grid(argv[3]))
    w.to_csv(argv[4], index=False)
    print(f"{len(w)} rows, {w['zone'].nunique()} zones, {len(w[['x', 'y']].drop_duplicates())} distinct cells, "
          f"farthest {w['cell_km'].max():.1f} km from its cell; wrote {argv[4]}")


if __name__ == "__main__":
    main()
