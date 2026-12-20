#!/usr/bin/env python3
"""Combine WMO checkpoints (agg_*.npz) + strict checkpoints (strict_*.npz)
-> data.json v2, pixels.csv, stats.json with strict clear-sky metrics."""
import json, calendar, csv
import numpy as np

YEARS = list(range(2019, 2026))
d = np.load('pixels.npz')
gid, lat, lon, county = d['gid'], d['lat'], d['lon'], d['county']
sel = np.where(county != '')[0]
lat, lon, county = lat[sel], lon[sel], county[sel]
n = len(sel)

sun = np.zeros((12, n)); ghi = np.zeros((12, n))
strict = np.zeros((3, 12, n))  # 0 strict0 zen<90, 1 strict85, 2 clearish <=1
for y in YEARS:
    a = np.load(f'agg_{y}.npz'); sun += a['sun']; ghi += a['ghi']
    s = np.load(f'strict_{y}.npz'); strict += s['agg']

days = np.array([[calendar.monthrange(y, m)[1] for y in YEARS] for m in range(1, 13)]).sum(1)
def monthly(total): return total / len(YEARS)
sun_m, ghi_m = monthly(sun), ghi / days[:, None]
st_m = [monthly(strict[v]) for v in range(3)]
sun_a, ghi_a = sun_m.sum(0), ghi.sum(0) / days.sum()
st_a = [st_m[v].sum(0) for v in range(3)]

names = sorted(set(county.tolist()))
cidx = [names.index(c) for c in county]
def pack(annual, mon): return [[int(round(annual[i]))] + [int(round(v)) for v in mon[:, i]] for i in range(n)]
data = {
    "meta": {"source": "NREL NSRDB PSM v4 GOES CONUS, 2 km, 5-min sampled every 30 min",
             "years": YEARS, "pixels": int(n),
             "strict_def": "cloud_type == 0 (Clear) and solar zenith < 90 deg; any cloud disqualifies",
             "clearish_def": "cloud_type <= 1 (Clear or Probably Clear) and zenith < 90 deg",
             "sunshine_def": "DNI > 120 W/m2 (WMO)"},
    "counties": names,
    "lat": [round(float(x), 3) for x in lat],
    "lon": [round(float(x), 3) for x in lon],
    "county": cidx,
    "strict": pack(st_a[0], st_m[0]),
    "clearish": pack(st_a[2], st_m[2]),
    "sun": pack(sun_a, sun_m),
    "ghi": [[round(float(ghi_a[i]), 2)] + [round(float(v), 2) for v in ghi_m[:, i]] for i in range(n)],
}
json.dump(data, open('data.json', 'w'), separators=(',', ':'))

with open('pixels.csv', 'w', newline='') as fh:
    w = csv.writer(fh)
    w.writerow(['lat', 'lon', 'county',
                'strict_clear_hours_annual', 'strict_clear_hours_per_day'] +
               [f'strict_clear_hours_{m}' for m in range(1, 13)] +
               ['clear_or_probably_clear_hours_annual'] +
               [f'clear_or_probably_clear_hours_{m}' for m in range(1, 13)] +
               ['wmo_sun_hours_annual'] + [f'wmo_sun_hours_{m}' for m in range(1, 13)] +
               ['ghi_kwh_m2_day_annual'] + [f'ghi_kwh_m2_day_{m}' for m in range(1, 13)])
    for i in range(n):
        w.writerow([round(float(lat[i]), 4), round(float(lon[i]), 4), county[i],
                    round(float(st_a[0][i]), 1), round(float(st_a[0][i]) / 365.25, 2)] +
                   [round(float(v), 1) for v in st_m[0][:, i]] +
                   [round(float(st_a[2][i]), 1)] + [round(float(v), 1) for v in st_m[2][:, i]] +
                   [round(float(sun_a[i]), 1)] + [round(float(v), 1) for v in sun_m[:, i]] +
                   [round(float(ghi_a[i]), 3)] + [round(float(v), 3) for v in ghi_m[:, i]])

places = {
    'SF Sunset': (37.753, -122.494), 'SF Downtown': (37.774, -122.419),
    'Daly City': (37.687, -122.470), 'Pacifica': (37.613, -122.486),
    'Half Moon Bay': (37.492, -122.469), 'San Mateo': (37.563, -122.325),
    'Walnut Creek': (37.910, -122.065), 'Concord': (37.978, -122.031),
    'Livermore': (37.682, -121.768), 'San Jose': (37.338, -121.886),
    'Oakland': (37.804, -122.271), 'Berkeley': (37.871, -122.273),
    'Napa': (38.297, -122.286), 'Santa Rosa': (38.440, -122.714),
    'San Rafael': (37.973, -122.531), 'Vallejo': (38.104, -122.256),
    'Fairfield': (38.249, -122.040), 'Palo Alto': (37.441, -122.143),
}
stats = {"places": {}, "county_mean": {}, "extremes": {}, "percentiles": {}}
for name, (pla, plo) in places.items():
    i = int(np.argmin((lat - pla) ** 2 + (lon - plo) ** 2))
    stats['places'][name] = {
        'pixel_lat': round(float(lat[i]), 3), 'pixel_lon': round(float(lon[i]), 3),
        'county': str(county[i]),
        'strict_annual': round(float(st_a[0][i])),
        'strict_per_day': round(float(st_a[0][i]) / 365.25, 2),
        'strict_monthly': [round(float(v)) for v in st_m[0][:, i]],
        'strict85_annual': round(float(st_a[1][i])),
        'clearish_annual': round(float(st_a[2][i])),
        'clearish_monthly': [round(float(v)) for v in st_m[2][:, i]],
        'wmo_annual': round(float(sun_a[i])),
        'wmo_monthly': [round(float(v)) for v in sun_m[:, i]],
        'ghi_annual': round(float(ghi_a[i]), 2)}
for c in names:
    m = county == c
    stats['county_mean'][c] = {
        'strict': round(float(st_a[0][m].mean())),
        'clearish': round(float(st_a[2][m].mean())),
        'wmo': round(float(sun_a[m].mean()))}
for label, arr in [('strict', st_a[0]), ('clearish', st_a[2]), ('wmo', sun_a)]:
    i, j = int(np.argmax(arr)), int(np.argmin(arr))
    stats['extremes'][label] = {
        'max': {'lat': round(float(lat[i]), 3), 'lon': round(float(lon[i]), 3),
                'county': str(county[i]), 'annual': round(float(arr[i]))},
        'min': {'lat': round(float(lat[j]), 3), 'lon': round(float(lon[j]), 3),
                'county': str(county[j]), 'annual': round(float(arr[j]))}}
    stats['percentiles'][label] = {str(p): round(float(np.percentile(arr, p))) for p in [1, 5, 25, 50, 75, 95, 99]}
    mon = {'strict': st_m[0], 'clearish': st_m[2], 'wmo': sun_m}[label]
    stats['percentiles'][label + '_monthly'] = {
        str(p): round(float(np.percentile(mon, p))) for p in [1, 5, 50, 95, 99]}
json.dump(stats, open('stats.json', 'w'), indent=1)
print(json.dumps(stats, indent=1))
