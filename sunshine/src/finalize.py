#!/usr/bin/env python3
"""Combine yearly checkpoints -> data.json (for web), pixels.csv, stats.json."""
import json, calendar
import numpy as np

YEARS = list(range(2019, 2026))
d = np.load('pixels.npz')
gid, lat, lon, county = d['gid'], d['lat'], d['lon'], d['county']
sel = np.where(county != '')[0]
lat, lon, county = lat[sel], lon[sel], county[sel]

sun = np.zeros((12, len(sel)))   # total sunshine hours over years, per month
ghi = np.zeros((12, len(sel)))   # total kWh/m2 over years, per month
for y in YEARS:
    a = np.load(f'agg_{y}.npz')
    sun += a['sun']; ghi += a['ghi']

days = np.array([[calendar.monthrange(y, m)[1] for y in YEARS] for m in range(1, 13)]).sum(1)
sun_m = sun / len(YEARS)                      # mean sunshine hours per month
ghi_m = ghi / days[:, None]                   # mean daily GHI kWh/m2/day
sun_a = sun_m.sum(0)
ghi_a = ghi.sum(0) / days.sum()

names = sorted(set(county.tolist()))
cidx = [names.index(c) for c in county]
data = {
    "meta": {"source": "NREL NSRDB PSM v4 GOES CONUS, 2 km, 5-min",
             "years": YEARS, "pixels": int(len(sel)),
             "sunshine_def": "DNI > 120 W/m2 (WMO)"},
    "counties": names,
    "lat": [round(float(x), 3) for x in lat],
    "lon": [round(float(x), 3) for x in lon],
    "county": cidx,
    # [annual, Jan..Dec]
    "sun": [[int(round(sun_a[i]))] + [int(round(v)) for v in sun_m[:, i]] for i in range(len(sel))],
    "ghi": [[round(float(ghi_a[i]), 2)] + [round(float(v), 2) for v in ghi_m[:, i]] for i in range(len(sel))],
}
json.dump(data, open('data.json', 'w'), separators=(',', ':'))

import csv
with open('pixels.csv', 'w', newline='') as fh:
    w = csv.writer(fh)
    w.writerow(['lat', 'lon', 'county', 'sun_hours_annual'] +
               [f'sun_hours_{m}' for m in range(1, 13)] +
               ['ghi_kwh_m2_day_annual'] + [f'ghi_kwh_m2_day_{m}' for m in range(1, 13)])
    for i in range(len(sel)):
        w.writerow([round(float(lat[i]), 4), round(float(lon[i]), 4), county[i],
                    round(float(sun_a[i]), 1)] + [round(float(v), 1) for v in sun_m[:, i]] +
                   [round(float(ghi_a[i]), 3)] + [round(float(v), 3) for v in ghi_m[:, i]])

places = {
    'SF Sunset': (37.753, -122.494), 'SF Downtown': (37.774, -122.419),
    'Daly City': (37.687, -122.470), 'Pacifica': (37.613, -122.486),
    'San Mateo': (37.563, -122.325), 'Walnut Creek': (37.910, -122.065),
    'Concord': (37.978, -122.031), 'Livermore': (37.682, -121.768),
    'San Jose': (37.338, -121.886), 'Oakland': (37.804, -122.271),
    'Berkeley': (37.871, -122.273), 'Napa': (38.297, -122.286),
    'Santa Rosa': (38.440, -122.714), 'San Rafael': (37.973, -122.531),
    'Vallejo': (38.104, -122.256), 'Fairfield': (38.249, -122.040),
    'Half Moon Bay': (37.492, -122.469), 'Palo Alto': (37.441, -122.143),
}
stats = {"places": {}, "county_mean_annual_sun": {}, "extremes": {}}
for name, (pla, plo) in places.items():
    i = int(np.argmin((lat - pla) ** 2 + (lon - plo) ** 2))
    stats['places'][name] = {
        'pixel_lat': round(float(lat[i]), 3), 'pixel_lon': round(float(lon[i]), 3),
        'county': str(county[i]),
        'sun_annual': round(float(sun_a[i])),
        'sun_monthly': [round(float(v)) for v in sun_m[:, i]],
        'ghi_annual': round(float(ghi_a[i]), 2)}
for c in names:
    m = county == c
    stats['county_mean_annual_sun'][c] = round(float(sun_a[m].mean()))
i = int(np.argmax(sun_a)); j = int(np.argmin(sun_a))
stats['extremes'] = {
    'max': {'lat': round(float(lat[i]), 3), 'lon': round(float(lon[i]), 3),
            'county': str(county[i]), 'sun_annual': round(float(sun_a[i]))},
    'min': {'lat': round(float(lat[j]), 3), 'lon': round(float(lon[j]), 3),
            'county': str(county[j]), 'sun_annual': round(float(sun_a[j]))}}
json.dump(stats, open('stats.json', 'w'), indent=1)
print(json.dumps(stats, indent=1))
