#!/usr/bin/env python3
"""Aggregate NSRDB PSM v4 GOES CONUS (2 km, 5 min) via HSDS for Bay Area pixels.

Per pixel, per calendar month (local time approx. UTC-8), averaged over years:
  - sunshine hours: time with DNI > 120 W/m2 (WMO definition)
  - mean daily GHI: kWh/m2/day
Years 2019-2025. Checkpoint per year in agg_<year>.npz.
"""
import os, sys, time, calendar
import numpy as np
from concurrent.futures import ThreadPoolExecutor, as_completed
import h5pyd

os.chdir(os.path.dirname(os.path.abspath(__file__)))
YEARS = [int(a) for a in sys.argv[1:]] or list(range(2019, 2026))
d = np.load('pixels.npz')
gid, lat, lon, county = d['gid'], d['lat'], d['lon'], d['county']
sel = np.where(county != '')[0]          # indices into bbox arrays
sgid = gid[sel]
# contiguous gid runs (one per longitude column segment)
runs = []
start = 0
for i in range(1, len(sgid) + 1):
    if i == len(sgid) or sgid[i] != sgid[i - 1] + 1:
        runs.append((int(sgid[start]), int(sgid[i - 1]) + 1, start, i))
        start = i
print(f"{len(sel)} county pixels in {len(runs)} gid runs", flush=True)

def month_index(year):
    """Month (0-11) per 5-min timestep, local time = UTC-8."""
    n = 105408 if calendar.isleap(year) else 105120
    mins = np.arange(n) * 5 - 8 * 60
    days = np.floor_divide(mins, 1440)  # days since Jan 1 local (may be -1)
    mdays = [calendar.monthrange(year, m)[1] for m in range(1, 13)]
    bounds = np.cumsum([0] + mdays)
    month = np.searchsorted(bounds, days, side='right') - 1
    return np.clip(month, 0, 11), n

def fetch_run(year, run):
    g0, g1, s0, s1 = run
    month, n = month_index(year)
    sun = np.zeros((12, s1 - s0))
    ghi = np.zeros((12, s1 - s0))
    path = f"/nrel/nsrdb/GOES/conus/v4.0.0/nsrdb_conus_{year}.h5"
    BLOCK = 200000  # whole year in one request per variable
    STEP = 6  # sample every 30 min from the 5-min data
    for attempt in range(4):
        try:
            sun[:] = 0; ghi[:] = 0
            with h5pyd.File(path) as f:
                for t0 in range(0, n, BLOCK):
                    t1 = min(n, t0 + BLOCK)
                    mb = month[t0:t1:STEP]
                    dni = f['dni'][t0:t1:STEP, g0:g1]
                    for m in range(12):
                        if (mb == m).any():
                            sun[m] += (dni[mb == m] > 120).sum(axis=0) * (STEP * 5 / 60)
                    del dni
                    g = f['ghi'][t0:t1:STEP, g0:g1].astype(np.float64)
                    for m in range(12):
                        if (mb == m).any():
                            ghi[m] += g[mb == m].sum(axis=0) * (STEP * 5 / 60) / 1000
                    del g
            return s0, s1, sun, ghi
        except Exception as e:
            print(year, run, 'attempt', attempt, type(e).__name__, str(e)[:120], flush=True)
            time.sleep(5 * (attempt + 1))
    raise RuntimeError(f'fetch failed {year} {run}')

for year in YEARS:
    out = f'agg_{year}.npz'
    if os.path.exists(out):
        print(year, 'checkpoint exists, skip', flush=True)
        continue
    t = time.time()
    sun = np.zeros((12, len(sel)))
    ghi = np.zeros((12, len(sel)))
    done = 0
    with ThreadPoolExecutor(max_workers=8) as ex:
        futs = [ex.submit(fetch_run, year, r) for r in runs]
        for fut in as_completed(futs):
            s0, s1, s, g = fut.result()
            sun[:, s0:s1] = s
            ghi[:, s0:s1] = g
            done += 1
            if done % 20 == 0:
                print(year, f"{done}/{len(runs)} runs", round(time.time() - t), 's', flush=True)
    np.savez_compressed(out, sun=sun, ghi=ghi)
    print(year, 'done in', round(time.time() - t), 's; mean annual sun h',
          round(float(sun.sum(0).mean()), 1), flush=True)
print('ALL DONE')
