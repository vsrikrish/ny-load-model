"""Populated places in New York and its neighboring regions, each with its nearest TGW grid cell
(src/ny_load_model/data/neighbor_cities.csv).

Usage: python scripts/make_neighbor_cities.py <cities15000.txt> <TGW grid table> <out CSV>

<cities15000.txt>: GeoNames' table of cities of more than 15,000 people, and capitals
(https://download.geonames.org/export/dump/cities15000.zip, CC BY 4.0).
<TGW grid table>: the grid's 1-based indices and coordinates, printed on Hopper by CDO (Climate Data Operators) from
any TGW file, e.g.
    module load cdo/2.0.0
    cdo -s -outputtab,xind,yind,lat,lon -seltimestep,1 -selname,T2 <TGW file> > tgw_grid.txt
x is WRF's west_east index and y its south_north index.

Keeps populated places (feature class P) in New York, New England, Ontario, and the states PJM serves and DC, and
gives each the grid cell whose center is nearest (great-circle distance). Quebec is left out because the GenX case
gives Hydro-Quebec no demand. The New York places are for checking the extraction against acorn-julia's zonal
temperature. GeoNames lists parts of some cities beside the city itself (New York City and its five boroughs;
Washington and 21 of its neighborhoods, most coded as ordinary places), so their populations overlap: the table is a
list of places whose cells to extract, not a set of weights. It does not assign places to load zones.
scripts/hopper/extract_tgw_cells.py extracts every distinct cell in it.

Columns: area, geonameid, name, country, admin1 (state, or 08 for Ontario), admin2 (county FIPS code in the US),
fcode (GeoNames feature code), lat, lon, population, x, y, cell_km (distance to the cell's center, km).
"""
import sys

import numpy as np
import pandas as pd

AREAS = {
    "New England": ("US", ["ME", "NH", "VT", "MA", "CT", "RI"]),
    # PJM serves all or parts of these states and DC (learn.pjm.com/who-is-pjm/where-we-operate, 2026-12-09)
    "PJM states": ("US", ["DE", "IL", "IN", "KY", "MD", "MI", "NJ", "NC", "OH", "PA", "TN", "VA", "WV", "DC"]),
    "Ontario": ("CA", ["08"]),
    "New York": ("US", ["NY"]),
}
GEONAMES_COLUMNS = ["geonameid", "name", "asciiname", "alternatenames", "lat", "lon", "fclass", "fcode", "country",
                    "cc2", "admin1", "admin2", "admin3", "admin4", "population", "elevation", "dem", "timezone",
                    "modified"]
EARTH_KM = 6371.0


def read_geonames(path) -> pd.DataFrame:
    return pd.read_csv(path, sep="\t", names=GEONAMES_COLUMNS, dtype={"admin1": str, "admin2": str},
                       keep_default_na=False, quoting=3)


def read_grid(path) -> pd.DataFrame:
    return pd.read_csv(path, sep=r"\s+", comment="#", names=["x", "y", "lat", "lon"])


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


def neighbor_cities(geonames: pd.DataFrame, grid: pd.DataFrame) -> pd.DataFrame:
    parts = []
    for area, (country, admin1) in AREAS.items():
        sel = geonames[(geonames["country"] == country) & geonames["admin1"].isin(admin1)
                       & (geonames["fclass"] == "P")]
        parts.append(sel.assign(area=area))
    cities = pd.concat(parts, ignore_index=True)
    idx, dist = nearest_cells(cities["lat"], cities["lon"], grid)
    cities["x"] = grid["x"].to_numpy()[idx]
    cities["y"] = grid["y"].to_numpy()[idx]
    cities["cell_km"] = np.round(dist, 2)
    cols = ["area", "geonameid", "asciiname", "country", "admin1", "admin2", "fcode", "lat", "lon", "population",
            "x", "y", "cell_km"]
    return cities[cols].rename(columns={"asciiname": "name"})


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 3:
        raise SystemExit(__doc__)
    cities = neighbor_cities(read_geonames(argv[0]), read_grid(argv[1]))
    cities.to_csv(argv[2], index=False)
    cells = cities[["x", "y"]].drop_duplicates()
    print(f"{len(cities)} cities, {len(cells)} distinct cells, farthest city {cities['cell_km'].max():.1f} km "
          f"from its cell; wrote {argv[2]}")


if __name__ == "__main__":
    main()
