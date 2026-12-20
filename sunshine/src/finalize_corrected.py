#!/usr/bin/env python3
"""Combine checkpoints -> data.json/pixels.csv/stats.json with cloud-mask
artifact correction (2026-12-19 debug).

Root cause of isolated low patches (South Bay salt ponds/bay shore, Grizzly
Bay, etc.): NSRDB cloud_type misclassifies bright water/salt surfaces as
Fog/Probably-Clear in some years (esp. 2019-2020), while DNI/GHI at the same
pixel remain normal vs neighbors. E.g. Aug 2019 at 37.42,-122.05: cloud_type
Clear only 37% of daytime samples (Fog 23%, Probably Clear 30%) vs 87% Clear
at the pixel 2 km west, yet DNI>120 fraction 0.906 vs 0.904 and mean GHI
542 vs 550 W/m2. By 2021 the same pixel classifies normally.

Correction (pixel x year x month, strict and clear+probably separately):
flag if cloud-metric deficit vs median of 12 nearest neighbors < -40 h/month
while WMO sunshine deficit > -20 h/month and GHI deficit > -0.25 kWh/m2/day
(irradiance says the sun was there; only the cloud mask disagrees), OR
deficit < -80 h/month and >4x the WMO deficit with GHI deficit > -0.7
(extreme cases like Grizzly Bay 2019-2020, where modeled GHI is also
dragged down but strict deficit is ~20x the WMO deficit).
Replace flagged values with neighbor median scaled by pixel/neighbor WMO
ratio (clipped 0.9-1.1). Two iterations, neighbor medians exclude flagged
cells. Raw values retained in pixels.csv with flag columns.

Masking: pixels whose annual strict/WMO ratio < 0.4 and strict deficit vs
neighbors < -500 h/yr (2 Point Reyes pixels; WMO/GHI also contaminated
there) are masked as no-data on the map (flag=2), raw values in CSV.
"""
import json, calendar, csv
import numpy as np
from scipy.spatial import cKDTree

YEARS = list(range(2019, 2026))
d = np.load('pixels.npz')
gid, lat, lon, county = d['gid'], d['lat'], d['lon'], d['county']
sel = np.where(county != '')[0]
lat, lon, county = lat[sel], lon[sel], county[sel]
n = len(sel)

# per year-month-pixel arrays
S = np.array([np.load(f'strict_{y}.npz')['agg'][0] for y in YEARS])   # strict
S85 = np.array([np.load(f'strict_{y}.npz')['agg'][1] for y in YEARS])
C = np.array([np.load(f'strict_{y}.npz')['agg'][2] for y in YEARS])   # clearish
W = np.array([np.load(f'agg_{y}.npz')['sun'] for y in YEARS])
G = np.array([np.load(f'agg_{y}.npz')['ghi'] for y in YEARS])

coords = np.column_stack([lat * 111.0, lon * 88.0])
idx = cKDTree(coords).query(coords, k=13)[1][:, 1:]  # 12 nearest neighbors

days = np.array([[calendar.monthrange(y, m)[1] for m in range(1, 13)]
                 for y in YEARS])[:, :, None].astype(float)

def neigh_median(a, bad=None):
    """Median over 12 neighbors for array shaped (year, month, pixel)."""
    vals = a[:, :, idx].astype(float)
    if bad is not None:
        vals = np.where(bad[:, :, idx], np.nan, vals)
    return np.nanmedian(vals, axis=3)

Wn = neigh_median(W)
Gn = neigh_median(G)
wd = W - Wn
gd = (G - Gn) / days
scale = np.clip(W / np.maximum(Wn, 1.0), 0.9, 1.1)

def correct(A):
    bad = np.zeros(A.shape, dtype=bool)
    out = A.copy()
    for _ in range(2):
        An = neigh_median(np.where(bad, np.nan, A), bad=None) \
            if bad.any() else neigh_median(A)
        # nanmedian over neighbors of A with flagged cells removed:
        vals = A[:, :, idx].astype(float)
        vals = np.where(bad[:, :, idx], np.nan, vals)
        An = np.nanmedian(vals, axis=3)
        ad = A - An
        new_bad = (((ad < -40) & (wd > -20) & (gd > -0.25)) |
                   ((ad < -80) & (ad < 4 * np.minimum(wd, 0)) & (gd > -0.7)))
        if (new_bad == bad).all():
            bad = new_bad
            break
        bad = new_bad
    vals = A[:, :, idx].astype(float)
    vals = np.where(bad[:, :, idx], np.nan, vals)
    An = np.nanmedian(vals, axis=3)
    out = np.where(bad, An * scale, A)
    return out, bad

S_corr, S_bad = correct(S)
C_corr, C_bad = correct(C)
# clear+probably must be >= strict
C_corr = np.maximum(C_corr, S_corr)

# Mask extreme contaminated pixels (Point Reyes pair)
strict_ann_raw = S.mean(0).sum(0)
wmo_ann = W.mean(0).sum(0)
neigh_ann = np.median(strict_ann_raw[idx], axis=1)
mask = (strict_ann_raw / np.maximum(wmo_ann, 1) < 0.4) & \
       (strict_ann_raw - neigh_ann < -500)
print('masked pixels:', int(mask.sum()),
      [(round(float(lat[i]), 2), round(float(lon[i]), 2)) for i in np.where(mask)[0]])
print('strict corrected pixel-month-years:', int(S_bad.sum()),
      'pixels:', int(S_bad.any(axis=(0, 1)).sum()))
print('clearish corrected pixel-month-years:', int(C_bad.sum()),
      'pixels:', int(C_bad.any(axis=(0, 1)).sum()))
print('strict corrected by year:', S_bad.sum(axis=(1, 2)).tolist())

flag = np.zeros(n, dtype=int)
flag[S_bad.any(axis=(0, 1)) | C_bad.any(axis=(0, 1))] = 1
flag[mask] = 2
corr_months = (S_bad | C_bad).sum(axis=(0, 1))

def monthly(total_years):  # (year,month,pixel) -> (month,pixel) mean
    return total_years.mean(0)

sun_m, ghi_m = monthly(W), G.sum(0) / np.array(
    [[calendar.monthrange(y, m)[1] for y in YEARS] for m in range(1, 13)]).sum(1)[:, None]
st_m, cl_m = monthly(S_corr), monthly(C_corr)
st_raw_m, cl_raw_m = monthly(S), monthly(C)
sun_a, ghi_a = sun_m.sum(0), G.sum() / 1  # placeholder replaced below
ghi_a = G.sum(axis=(0, 1)) / days.sum()
st_a, cl_a = st_m.sum(0), cl_m.sum(0)
st_raw_a, cl_raw_a = st_raw_m.sum(0), cl_raw_m.sum(0)

names = sorted(set(county.tolist()))
cidx = [names.index(c) for c in county]
def pack(annual, mon):
    return [[None] * 13 if mask[i] else
            [int(round(annual[i]))] + [int(round(v)) for v in mon[:, i]]
            for i in range(n)]

data = {
    "meta": {"source": "NREL NSRDB PSM v4 GOES CONUS, 2 km, 5-min sampled every 30 min",
             "years": YEARS, "pixels": int(n),
             "strict_def": "cloud_type == 0 (Clear) and solar zenith < 90 deg; any cloud disqualifies",
             "clearish_def": "cloud_type <= 1 (Clear or Probably Clear) and zenith < 90 deg",
             "sunshine_def": "DNI > 120 W/m2 (WMO)",
             "artifact_correction": "Pixel-months where cloud-mask metric was >40 h/month below neighbor median while WMO/GHI were normal (bright water/salt-pond misclassification as fog, esp. 2019-2020) replaced by neighbor-median estimate scaled by WMO ratio; flag=1. flag=2 masked no-data (2 Point Reyes pixels, all metrics contaminated). Raw values in pixels.csv."},
    "counties": names,
    "lat": [round(float(x), 3) for x in lat],
    "lon": [round(float(x), 3) for x in lon],
    "county": cidx,
    "flag": flag.tolist(),
    "strict": pack(st_a, st_m),
    "clearish": pack(cl_a, cl_m),
    "sun": pack(sun_a, sun_m),
    "ghi": [[None] * 13 if mask[i] else
            [round(float(ghi_a[i]), 2)] + [round(float(v), 2) for v in ghi_m[:, i]]
            for i in range(n)],
}
json.dump(data, open('data.json', 'w'), separators=(',', ':'))

with open('pixels.csv', 'w', newline='') as fh:
    w = csv.writer(fh)
    w.writerow(['lat', 'lon', 'county', 'flag', 'corrected_pixel_months',
                'strict_clear_hours_annual', 'strict_clear_hours_per_day'] +
               [f'strict_clear_hours_{m}' for m in range(1, 13)] +
               ['strict_clear_hours_annual_raw'] +
               ['clear_or_probably_clear_hours_annual'] +
               [f'clear_or_probably_clear_hours_{m}' for m in range(1, 13)] +
               ['clear_or_probably_clear_hours_annual_raw'] +
               ['wmo_sun_hours_annual'] + [f'wmo_sun_hours_{m}' for m in range(1, 13)] +
               ['ghi_kwh_m2_day_annual'] + [f'ghi_kwh_m2_day_{m}' for m in range(1, 13)])
    for i in range(n):
        w.writerow([round(float(lat[i]), 4), round(float(lon[i]), 4), county[i],
                    int(flag[i]), int(corr_months[i]),
                    round(float(st_a[i]), 1), round(float(st_a[i]) / 365.25, 2)] +
                   [round(float(v), 1) for v in st_m[:, i]] +
                   [round(float(st_raw_a[i]), 1)] +
                   [round(float(cl_a[i]), 1)] + [round(float(v), 1) for v in cl_m[:, i]] +
                   [round(float(cl_raw_a[i]), 1)] +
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
stats = {"places": {}, "county_mean": {}, "extremes": {}, "percentiles": {},
         "artifact_correction": {
             "strict_pixel_month_years_corrected": int(S_bad.sum()),
             "strict_pixels_corrected": int(S_bad.any(axis=(0, 1)).sum()),
             "clearish_pixel_month_years_corrected": int(C_bad.sum()),
             "masked_pixels": int(mask.sum()),
             "masked_locations": [[round(float(lat[i]), 2), round(float(lon[i]), 2)]
                                  for i in np.where(mask)[0]]}}
for name, (pla, plo) in places.items():
    i = int(np.argmin((lat - pla) ** 2 + (lon - plo) ** 2))
    stats['places'][name] = {
        'pixel_lat': round(float(lat[i]), 3), 'pixel_lon': round(float(lon[i]), 3),
        'county': str(county[i]), 'flag': int(flag[i]),
        'strict_annual': round(float(st_a[i])),
        'strict_annual_raw': round(float(st_raw_a[i])),
        'strict_per_day': round(float(st_a[i]) / 365.25, 2),
        'strict_monthly': [round(float(v)) for v in st_m[:, i]],
        'clearish_annual': round(float(cl_a[i])),
        'clearish_monthly': [round(float(v)) for v in cl_m[:, i]],
        'wmo_annual': round(float(sun_a[i])),
        'wmo_monthly': [round(float(v)) for v in sun_m[:, i]],
        'ghi_annual': round(float(ghi_a[i]), 2)}
for c in names:
    m = (county == c) & ~mask
    stats['county_mean'][c] = {
        'strict': round(float(st_a[m].mean())),
        'strict_raw': round(float(st_raw_a[m].mean())),
        'clearish': round(float(cl_a[m].mean())),
        'wmo': round(float(sun_a[m].mean()))}
for label, arr, mon in [('strict', st_a, st_m), ('clearish', cl_a, cl_m),
                        ('wmo', sun_a, sun_m)]:
    a = np.where(mask, np.nan, arr)
    i, j = int(np.nanargmax(a)), int(np.nanargmin(a))
    stats['extremes'][label] = {
        'max': {'lat': round(float(lat[i]), 3), 'lon': round(float(lon[i]), 3),
                'county': str(county[i]), 'annual': round(float(arr[i]))},
        'min': {'lat': round(float(lat[j]), 3), 'lon': round(float(lon[j]), 3),
                'county': str(county[j]), 'annual': round(float(arr[j]))}}
    stats['percentiles'][label] = {str(p): round(float(np.nanpercentile(a, p)))
                                   for p in [1, 5, 25, 50, 75, 95, 99]}
    stats['percentiles'][label + '_monthly'] = {
        str(p): round(float(np.percentile(mon[:, ~mask], p))) for p in [1, 5, 50, 95, 99]}
json.dump(stats, open('stats.json', 'w'), indent=1)
print(json.dumps(stats['artifact_correction'], indent=1))
print(json.dumps(stats['county_mean'], indent=1))
chg = st_a - st_raw_a
print('annual strict change: >20h', int((chg > 20).sum()),
      '>50h', int((chg > 50).sum()), '>100h', int((chg > 100).sum()),
      'max', round(float(chg.max()), 1))
for j in np.argsort(-chg)[:15]:
    print(round(float(lat[j]), 2), round(float(lon[j]), 2), county[j],
          int(st_raw_a[j]), '->', int(st_a[j]))
