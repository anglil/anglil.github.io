#!/usr/bin/env python3
"""Global city labels + coastline from Natural Earth (public domain).
Cities: ne_10m_populated_places_simple, tiered by scalerank/population.
Coastline: ne_50m_coastline simplified ~0.02 deg for global zooms;
the existing TIGER Bay Area shoreline remains at high zoom there.
"""
import json, os
os.chdir(os.path.dirname(os.path.abspath(__file__)))

d = json.load(open('global-src/ne_places.geojson'))
cities = []
for f in d['features']:
    p = f['properties']
    sr, pop = p['scalerank'], p['pop_max'] or 0
    if sr <= 1 or pop >= 5_000_000:
        tier = 1
    elif sr <= 3 or pop >= 1_000_000:
        tier = 2
    elif sr <= 5 or pop >= 300_000:
        tier = 3
    elif sr <= 7 or pop >= 100_000:
        tier = 4
    else:
        continue
    cities.append({'name': p['name'], 'lat': round(p['latitude'], 3),
                   'lon': round(p['longitude'], 3), 'tier': tier,
                   'pop': int(pop), 'country': p['adm0name']})
cities.sort(key=lambda c: -c['pop'])
json.dump(cities, open('cities_global.json', 'w'), separators=(',', ':'))
from collections import Counter
print('cities', len(cities), Counter(c['tier'] for c in cities),
      os.path.getsize('cities_global.json'))

from shapely.geometry import shape, mapping
c = json.load(open('global-src/ne_coast50.geojson'))
feats = []
for f in c['features']:
    g = shape(f['geometry']).simplify(0.02, preserve_topology=False)
    if g.is_empty:
        continue
    m = mapping(g)
    def rnd(coords):
        if isinstance(coords[0], (int, float)):
            return [round(coords[0], 3), round(coords[1], 3)]
        return [rnd(x) for x in coords]
    feats.append({'type': 'Feature', 'properties': {'kind': 'coastline'},
                  'geometry': {'type': m['type'], 'coordinates': rnd(m['coordinates'])}})
out = {'type': 'FeatureCollection', 'features': feats}
json.dump(out, open('coastline_global.geojson', 'w'), separators=(',', ':'))
print('coastline feats', len(feats), os.path.getsize('coastline_global.geojson'))
