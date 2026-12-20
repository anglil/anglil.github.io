#!/usr/bin/env python3
"""Finalize global ERA5 climatology -> quantized base64-gzip for GitHub Pages.

Grid shipped: 0.5 x 0.5 deg (360 lat bands x 720 lon bands), area-mean
aggregated from ERA5 0.25 deg. Layout: [metric][month][lat][lon] uint8,
metrics strict/clearish/sun (monthly hours / 3) and ghi (kWh/m2/day / 0.04).
Lat bands north->south starting 90..89.5, lon bands west->east -180..-179.5.
Annual values in the UI are sums of monthly (GHI: day-weighted mean).
"""
import os, json, gzip, base64
import numpy as np

os.chdir(os.path.dirname(os.path.abspath(__file__)))
YEARS = list(range(2020, 2023))
acc = None; counts = np.zeros(12, dtype=np.int64)
for y in YEARS:
    d = np.load(f'global_era5_{y}.npz')
    acc = d['acc'].astype(np.float64) if acc is None else acc + d['acc']
    counts += d['counts']
print('counts per month (samples over 5y):', counts.tolist())
# monthly climatology at 0.25 deg: [4,12,721,1440]
clim = np.empty_like(acc)
clim[:3] = acc[:3] / len(YEARS)                    # hours per month
clim[3] = acc[3] / counts[None, :, None, None] * 24 / 1000  # kWh/m2/day

lat_src = 90 - 0.25 * np.arange(721)
lon_src = 0.25 * np.arange(1440)
lon_src = np.where(lon_src >= 180, lon_src - 360, lon_src)
lat_band = np.clip(((90 - lat_src) / 0.5).astype(int), 0, 359)
lon_band = np.clip(((lon_src + 180) / 0.5).astype(int), 0, 719)

out = np.zeros((4, 12, 360, 720), dtype=np.float64)
wsum = np.zeros((360, 720), dtype=np.float64)
# cos(lat) area weights
w = np.cos(np.radians(np.clip(lat_src, -89.9, 89.9)))[:, None] * np.ones((1, 1440))
np.add.at(wsum, (np.repeat(lat_band, 1440), np.tile(lon_band, 721)), w.ravel())
for mi in range(4):
    for mo in range(12):
        s = np.zeros((360, 720))
        np.add.at(s, (np.repeat(lat_band, 1440), np.tile(lon_band, 721)),
                  (clim[mi, mo] * w).ravel())
        out[mi, mo] = s / wsum

q = np.empty(out.shape, dtype=np.uint8)
q[:3] = np.clip(np.round(out[:3] / 3), 0, 255)
q[3] = np.clip(np.round(out[3] / 0.04), 0, 255)
raw = q.tobytes()
gz = gzip.compress(raw, compresslevel=9)
b64 = base64.b64encode(gz).decode()
with open('global_data.b64', 'w') as f:
    for i in range(0, len(b64), 100):
        f.write(b64[i:i+100] + '\n')
print('raw MB', len(raw)/1e6, 'gz MB', len(gz)/1e6, 'b64 MB', len(b64)/1e6)

def cell(lat, lon):
    i = min(359, max(0, int((90 - lat) / 0.5)))
    j = min(719, max(0, int((lon + 180) / 0.5)))
    return i, j

def vals(lat, lon):
    i, j = cell(lat, lon)
    r = {}
    for mi, name in enumerate(['strict', 'clearish', 'sun']):
        r[name + '_annual_h'] = round(float(out[mi, :, i, j].sum()))
        r[name + '_monthly_h'] = [round(float(x)) for x in out[mi, :, i, j]]
    r['ghi_annual'] = round(float(np.average(out[3, :, i, j],
        weights=[31,28.25,31,30,31,30,31,31,30,31,30,31])), 2)
    return r

CITIES = {
    'San Francisco': (37.77, -122.42), 'Los Angeles': (34.05, -118.24),
    'Phoenix': (33.45, -112.07), 'New York': (40.71, -74.01),
    'London': (51.51, -0.13), 'Madrid': (40.42, -3.70),
    'Cairo': (30.04, 31.24), 'Nairobi': (-1.29, 36.82),
    'Mumbai': (19.08, 72.88), 'Singapore': (1.35, 103.82),
    'Tokyo': (35.68, 139.69), 'Sydney': (-33.87, 151.21),
    'Perth': (-31.95, 115.86), 'Reykjavik': (64.15, -21.94),
    'Anchorage': (61.22, -149.90), 'Honolulu': (21.31, -157.86),
    'Mexico City': (19.43, -99.13), 'Sao Paulo': (-23.55, -46.63),
    'Atacama (Calama)': (-22.46, -68.93), 'Sahara (Tamanrasset)': (22.79, 5.52),
    'Yuma': (32.69, -114.62), 'Bergen': (60.39, 5.32),
    'Torshavn': (62.01, -6.77), 'Ushuaia': (-54.80, -68.30),
}
stats = {'years': YEARS, 'grid_deg': 0.5, 'source_grid_deg': 0.25,
         'cities': {k: vals(*v) for k, v in CITIES.items()}}
for mi, name in enumerate(['strict', 'clearish', 'sun']):
    annual = out[mi].sum(axis=0)
    i, j = np.unravel_index(np.argmax(annual), annual.shape)
    stats[name + '_max'] = {'h': round(float(annual[i, j])),
                            'lat': 89.75 - 0.5 * int(i), 'lon': -179.75 + 0.5 * int(j)}
    # min excluding polar rows (|lat|>80) where winter darkness dominates
    sub = annual.copy(); sub[:20] = 1e9; sub[-20:] = 1e9
    i, j = np.unravel_index(np.argmin(sub), sub.shape)
    stats[name + '_min_nonpolar'] = {'h': round(float(sub[i, j])),
                            'lat': 89.75 - 0.5 * int(i), 'lon': -179.75 + 0.5 * int(j)}
ghi_ann = np.average(out[3], axis=0, weights=[31,28.25,31,30,31,30,31,31,30,31,30,31])
i, j = np.unravel_index(np.argmax(ghi_ann), ghi_ann.shape)
stats['ghi_max'] = {'kwh_m2_day': round(float(ghi_ann[i, j]), 2),
                    'lat': 89.75 - 0.5 * int(i), 'lon': -179.75 + 0.5 * int(j)}
json.dump(stats, open('global_stats.json', 'w'), indent=1)
print(json.dumps(stats, indent=1)[:4000])
np.save('global_clim_05.npy', out.astype(np.float32))
