#!/usr/bin/env python3
"""Build high-resolution county/shoreline GeoJSON + city labels for the
Bay Area sunshine map.

Sources (public domain, U.S. Census Bureau TIGER/Line 2024):
  - County polygons:  TIGER2024/COUNTY/tl_2024_us_county.zip
  - Area water:       TIGER2024/AREAWATER/tl_2024_<county FIPS>_areawater.zip
                      (bay/estuary H2051 + ocean/sea H2053 -> shoreline)
  - City label points: TIGER2024/PLACE/tl_2024_06_place.zip
                      (INTPTLAT/INTPTLON internal points; San Francisco's
                      internal point falls in the ocean because the place
                      polygon includes the Farallon Islands, so it is
                      overridden to the city proper)

Outputs (next to this script):
  - counties.geojson : 9 county polygons (simplified, ~5 m tolerance)
                       + 1 shoreline MultiLineString feature
                       (kind="shoreline", ~11 m tolerance). Coordinates
                       rounded to 5 decimals (~1 m).
  - cities.json      : [{name, lat, lon, tier}] label points. Tier 1 =
                       major cities (shown zoomed out) .. tier 4 = small
                       towns (shown only zoomed in). The page additionally
                       declutters labels by screen-space overlap.

Requires: shapely, pyshp (in the project venv). Downloads are cached in
/tmp/tiger-cache (override with $TIGER_CACHE).
"""
import json
import os
import urllib.request
import zipfile

import shapefile
from shapely import get_coordinates
from shapely.geometry import Point, mapping, shape
from shapely.ops import unary_union

CACHE = os.environ.get("TIGER_CACHE", "/tmp/tiger-cache")
BASE = "https://www2.census.gov/geo/tiger/TIGER2024"
COUNTIES = {  # FIPS -> name, the nine Bay Area counties
    "06001": "Alameda", "06013": "Contra Costa", "06041": "Marin",
    "06055": "Napa", "06075": "San Francisco", "06081": "San Mateo",
    "06085": "Santa Clara", "06095": "Solano", "06097": "Sonoma",
}
HERE = os.path.dirname(os.path.abspath(__file__))


def fetch(url, dest):
    if not os.path.exists(dest):
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        print("downloading", url)
        urllib.request.urlretrieve(url, dest)
    return dest


def unzip(path):
    out = path[:-4] + "_unzipped"
    if not os.path.isdir(out):
        with zipfile.ZipFile(path) as z:
            z.extractall(out)
    shp = [os.path.join(out, f) for f in os.listdir(out) if f.endswith(".shp")]
    assert len(shp) == 1, shp
    return shp[0]


def read_records(shp_path):
    r = shapefile.Reader(shp_path)
    for sr in r.iterShapeRecords():
        yield sr.record.as_dict(), shape(sr.shape.__geo_interface__)


def rounded(geom, nd=5):
    """GeoJSON mapping with coordinates rounded to nd decimals."""
    m = mapping(geom)

    def rnd(c):
        if isinstance(c[0], (int, float)):
            return [round(c[0], nd), round(c[1], nd)]
        return [rnd(x) for x in c]

    return {"type": m["type"], "coordinates": rnd(m["coordinates"])}


def main():
    county_shp = unzip(fetch(f"{BASE}/COUNTY/tl_2024_us_county.zip",
                              f"{CACHE}/tl_2024_us_county.zip"))
    counties = {}
    for rec, geom in read_records(county_shp):
        if rec["GEOID"] in COUNTIES:
            counties[rec["GEOID"]] = (COUNTIES[rec["GEOID"]], geom)
    assert len(counties) == 9, counties.keys()
    county_union = unary_union([g for _, g in counties.values()])

    # --- shoreline: boundary of bay/ocean area-water that touches land ---
    all_water, big_water = [], []
    for fips in COUNTIES:
        shp = unzip(fetch(f"{BASE}/AREAWATER/tl_2024_{fips}_areawater.zip",
                          f"{CACHE}/tl_2024_{fips}_areawater.zip"))
        for rec, geom in read_records(shp):
            all_water.append(geom)
            if rec["MTFCC"] in ("H2051", "H2053"):  # bay/estuary, ocean/sea
                big_water.append(geom)
    land = county_union.difference(unary_union(all_water))
    # Water boundary within ~33 m of land = waterfront; this drops the
    # offshore county-clipping edges of the ocean polygons.
    shoreline = unary_union(big_water).boundary.intersection(land.buffer(0.0003))
    shoreline = shoreline.simplify(0.0001)  # ~11 m
    # Drop specks shorter than ~150 m (tiny islets/pond fragments).
    parts = [g for g in getattr(shoreline, "geoms", [shoreline])
             if g.length > 0.0015]
    from shapely.geometry import MultiLineString
    shoreline = MultiLineString([list(g.coords) for g in parts])

    features = []
    for fips in sorted(counties):
        name, geom = counties[fips]
        geom = geom.simplify(0.00005, preserve_topology=True)  # ~5 m
        features.append({
            "type": "Feature",
            "properties": {"name": name, "kind": "county", "fips": fips},
            "geometry": rounded(geom),
        })
        print(name, "county coords", len(get_coordinates(geom)))
    features.append({
        "type": "Feature",
        "properties": {"name": "Shoreline", "kind": "shoreline"},
        "geometry": rounded(shoreline),
    })
    print("shoreline coords", len(get_coordinates(shoreline)),
          "parts", len(parts))
    out = os.path.join(HERE, "counties.geojson")
    with open(out, "w") as f:
        json.dump({"type": "FeatureCollection", "features": features},
                  f, separators=(",", ":"))
    print(out, os.path.getsize(out), "bytes")

    # --- city labels ------------------------------------------------------
    # Tier by prominence: 1 major (visible zoomed out) .. 4 small towns.
    tier1 = {"San Francisco", "Oakland", "San Jose", "Santa Rosa", "Napa",
             "Vallejo", "Fairfield", "Concord", "Antioch", "Richmond",
             "Berkeley", "San Rafael", "Petaluma", "Fremont", "Hayward",
             "San Mateo", "Palo Alto", "Livermore", "Vacaville",
             "Half Moon Bay", "Gilroy"}
    tier2 = {"Alameda", "San Leandro", "Union City", "Newark", "Milpitas",
             "Santa Clara", "Sunnyvale", "Mountain View", "Redwood City",
             "Daly City", "Pacifica", "South San Francisco", "San Bruno",
             "Burlingame", "Novato", "Sonoma", "Walnut Creek",
             "Pleasanton", "Dublin", "San Ramon", "Danville", "Brentwood",
             "Pittsburg", "Martinez", "Benicia", "Suisun City",
             "American Canyon", "Rohnert Park", "Windsor", "Healdsburg",
             "Morgan Hill", "Campbell", "Los Gatos", "Cupertino",
             "Los Altos", "Menlo Park", "Castro Valley", "Lafayette",
             "Moraga", "Orinda", "Pleasant Hill", "Oakley", "Rio Vista",
             "Dixon", "Cloverdale", "Sebastopol"}
    tier3 = {"Albany", "El Cerrito", "Emeryville", "Piedmont", "San Pablo",
             "Pinole", "Hercules", "Clayton", "Belmont", "San Carlos",
             "Foster City", "Millbrae", "Brisbane", "East Palo Alto",
             "Atherton", "Woodside", "Portola Valley", "Los Altos Hills",
             "Saratoga", "Monte Sereno", "Mill Valley", "Sausalito",
             "Tiburon", "Larkspur", "Corte Madera", "San Anselmo",
             "Fairfax", "Cotati", "Yountville", "St. Helena", "Calistoga",
             "Alamo", "Blackhawk", "Discovery Bay", "Bethel Island",
             "San Lorenzo", "Ashland", "Cherryland", "Bodega Bay",
             "Point Reyes Station", "Stinson Beach", "Bolinas",
             "Guerneville", "Forestville", "Occidental", "Glen Ellen",
             "Kenwood", "Boyes Hot Springs", "El Verano", "Angwin",
             "San Martin", "Sunol", "Byron", "Knightsen", "Crockett",
             "Rodeo", "El Sobrante", "Bay Point", "Pacheco",
             "North Richmond", "Montara", "El Granada", "Moss Beach",
             "Pescadero", "La Honda", "Stanford", "Hillsborough", "Colma",
             "Belvedere", "Ross", "Kentfield", "Inverness", "Tomales",
             "Jenner", "Sea Ranch", "Geyserville", "Windsor"}
    overrides = {"San Francisco": (37.7749, -122.4194)}  # see docstring

    place_shp = unzip(fetch(f"{BASE}/PLACE/tl_2024_06_place.zip",
                            f"{CACHE}/tl_2024_06_place.zip"))
    cities, seen = [], set()
    for rec, _geom in read_records(place_shp):
        name = rec["NAME"]
        lat, lon = float(rec["INTPTLAT"]), float(rec["INTPTLON"])
        if name in overrides:
            lat, lon = overrides[name]
        if not county_union.contains(Point(lon, lat)):
            continue
        incorporated = rec["CLASSFP"].startswith("C")
        if name in tier1:
            tier = 1
        elif name in tier2:
            tier = 2
        elif name in tier3:
            tier = 3
        elif incorporated:
            tier = 4
        else:
            continue  # skip other CDPs (neighborhood-scale)
        if name in seen:  # e.g. two "Mountain View" places; keep the city
            if not incorporated:
                continue
            cities = [c for c in cities if c["name"] != name]
        seen.add(name)
        cities.append({"name": name, "lat": round(lat, 4),
                       "lon": round(lon, 4), "tier": tier})
    cities.sort(key=lambda c: (c["tier"], c["name"]))
    out = os.path.join(HERE, "cities.json")
    with open(out, "w") as f:
        json.dump(cities, f, separators=(",", ":"))
    from collections import Counter
    print(out, len(cities), "cities", Counter(c["tier"] for c in cities),
          os.path.getsize(out), "bytes")
    missing = (tier1 | tier2 | tier3) - seen
    if missing:
        print("WARNING tier-listed but not found:", sorted(missing))


if __name__ == "__main__":
    main()
