#!/usr/bin/env python3
"""Calibrate ERA5 proxy thresholds against NSRDB/station targets.
Samples 2021 every 3rd day, 12h rotating (244 samples), 5 variables,
threshold sweep at target city cells only (full grids downloaded)."""
import os, datetime, json
import numpy as np
from concurrent.futures import ThreadPoolExecutor, as_completed
src = open('aggregate_global.py').read()
head = src.split('for year in YEARS:')[0]
exec(head)
VARS5 = ['total_cloud_cover', 'surface_solar_radiation_downwards',
         'total_sky_direct_solar_radiation_at_surface',
         'surface_solar_radiation_downward_clear_sky',
         'clear_sky_direct_solar_radiation_at_surface']
CITIES = {  # name: (lat, lon, target strict, clearish, sun)
 'SF': (37.77, -122.42, 2377, 2966, 3347),
 'WalnutCreek': (37.91, -122.07, 3065, 3235, 3551),
 'London': (51.48, -0.45, None, None, 1675),
 'Yuma': (32.69, -114.62, None, None, 4015),
 'Singapore': (1.35, 103.82, None, None, 2050),
 'Sahara': (22.79, 5.52, None, None, None),
 'Atacama': (-22.45, -68.93, None, None, None),
 'Perth': (-31.95, 115.86, None, None, 3212),
 'Reykjavik': (64.15, -21.94, None, None, 1326),
}
cells = {}
for name, (lat, lon, *_ ) in CITIES.items():
    cells[name] = (int(round((90 - lat) / 0.25)), int(round((lon % 360) / 0.25)))
samples = []
day = datetime.date(2021, 1, 1)
while day.year == 2021:
    if day.timetuple().tm_yday % 3 == 0:
        offset = day.timetuple().tm_yday % 12
        for h in range(offset, 24, 12):
            dt = datetime.datetime(2021, day.month, day.day, h)
            samples.append((dt, int((dt - EPOCH).total_seconds() // 3600)))
    day += datetime.timedelta(days=1)
print(len(samples), 'samples, weight', 8760 / len(samples))
W = 8760 / len(samples)  # each sample represents this many hours/year
acc = {name: {} for name in CITIES}
def add(name, key, val):
    acc[name][key] = acc[name].get(key, 0) + val * W
jobs = [(v, idx) for dt, idx in samples for v in VARS5]
by_idx = {idx: dt for dt, idx in samples}
pending = {}
with ThreadPoolExecutor(32) as ex:
    for b in range(0, len(jobs), 320):
        futs = {ex.submit(fetch, j): j for j in jobs[b:b+320]}
        for fut in as_completed(futs):
            var, idx, arr = fut.result()
            pending.setdefault(idx, {})[var] = arr
            if len(pending[idx]) < len(VARS5):
                continue
            d = pending.pop(idx); dt = by_idx[idx]
            cz = cos_zenith(dt)
            for name, (i, j) in cells.items():
                tcc = float(d[VARS5[0]][i, j]); ssrd = float(d[VARS5[1]][i, j]) / 3600
                fdir = float(d[VARS5[2]][i, j]) / 3600
                ssc = float(d[VARS5[3]][i, j]) / 3600
                fdc = float(d[VARS5[4]][i, j]) / 3600
                c = float(cz[i, j]); sun = c > 0
                for th in [0.01, 0.05, 0.1, 0.2, 0.3, 0.4, 0.5]:
                    add(name, f'tcc<={th}', sun and tcc <= th)
                if ssc > 20:
                    for th in [0.7, 0.8, 0.85, 0.9, 0.95]:
                        add(name, f'csi>{th}', sun and ssrd / ssc > th)
                if fdc > 20:
                    for th in [0.3, 0.5, 0.7, 0.85, 0.9]:
                        add(name, f'dir>{th}', sun and fdir / fdc > th)
                for floor in [0.05, 0.15, 0.25]:
                    dni = fdir / max(c, floor) if c > floor else 0
                    for th in [120, 200, 300]:
                        add(name, f'dni>{th}@{floor}', dni > th)
                # combined strict candidates
                add(name, 'tcc<=0.2&csi>0.85', sun and tcc <= 0.2 and ssc > 20 and ssrd / ssc > 0.85)
                add(name, 'tcc<=0.3&dir>0.7', sun and tcc <= 0.3 and fdc > 20 and fdir / fdc > 0.7)
        print('batch', b, flush=True)
for name, (lat, lon, ts, tc, tsun) in CITIES.items():
    print(f"\n{name} targets strict={ts} clearish={tc} sun={tsun}")
    for k, v in acc[name].items():
        print(f"  {k:18s} {v:7.0f}")
json.dump(acc, open('calibration.json', 'w'), indent=1)
