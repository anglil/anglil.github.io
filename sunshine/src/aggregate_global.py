#!/usr/bin/env python3
"""Global sunshine climatology from ERA5 (ARCO-ERA5 public zarr on GCS).

Why ERA5 for the global layer: NSRDB PSM v4 geostationary domains
(GOES full-disc Americas 2018-2025, MSG Europe/Africa to 2022,
Himawari Asia-Pacific to 2020, polar hourly) do not share common years,
leave polar/ocean gaps, and native 2-4 km global aggregation is
~20M pixels. ERA5 gives one consistent global 0.25-degree hourly
reanalysis. The Bay Area 2 km NSRDB layer remains unchanged on top.

Sampling: every 12 hours with the UTC offset rotating +1 h each day
(offset = day_of_year % 12), so over each 12-day cycle every local hour
is sampled equally; each sample weighted 12 h. Years 2020-2022 (reduced from 2020-2023 after a download timeout
lost an in-progress year; per-batch checkpointing added).
(Sampling reduced from 6-hourly after sustained download bandwidth
measured ~3 MB/s; monthly cell values rest on ~180 samples.)
Month assigned by UTC date.

Definitions (ERA5 proxies, labeled as such on the page). First version
used total_cloud_cover thresholds; validation showed ERA5 grid-box
cloud fraction is far harsher than a satellite pixel cloud mask
(SF strict 1,046 h vs NSRDB 2,377 h; London WMO proxy 2,678 h vs
station 1,675 h), so definitions were recalibrated against NSRDB
Bay Area values and station sunshine (calibrate_global.py, 242
samples of 2021): clear-sky index CSI = ssrd / ssrd_clear_sky
reproduces NSRDB strict/clear+probably at SF and Walnut Creek within
~1-5%, and direct-radiation ratio best matches station sunshine.
  strict   : CSI > 0.90 (surface solar radiation within 10% of
             clear-sky value), clear-sky ssrd > 20 W/m2, sun up
  clearish : CSI > 0.82, same guards
  sun (WMO proxy): direct radiation > 50% of clear-sky direct
             radiation, clear-sky direct > 20 W/m2, sun up
  ghi      : ssrd/3600 W/m2 mean -> kWh/m2/day = mean_W * 24/1000
Radiation variables are accumulations over the preceding hour.
"""
import os, time, datetime, calendar
import numpy as np
import requests
from numcodecs import Blosc
from concurrent.futures import ThreadPoolExecutor, as_completed

os.chdir(os.path.dirname(os.path.abspath(__file__)))
BASE = 'https://storage.googleapis.com/gcp-public-data-arco-era5/ar/full_37-1h-0p25deg-chunk-1.zarr-v3'
VARS = ['surface_solar_radiation_downwards',
        'surface_solar_radiation_downward_clear_sky',
        'total_sky_direct_solar_radiation_at_surface',
        'clear_sky_direct_solar_radiation_at_surface']
YEARS = list(range(2020, 2023))
EPOCH = datetime.datetime(1900, 1, 1)
NLAT, NLON = 721, 1440
LAT = 90 - 0.25 * np.arange(NLAT)
LON = 0.25 * np.arange(NLON)  # 0..359.75
sinlat = np.sin(np.radians(LAT)).astype(np.float32)[:, None]
coslat = np.cos(np.radians(LAT)).astype(np.float32)[:, None]
lonrad = np.radians(LON).astype(np.float32)[None, :]
blosc = Blosc()

def fetch(job):
    var, idx = job
    for attempt in range(10):
        try:
            r = requests.get(f'{BASE}/{var}/{idx}.0.0', timeout=120)
            r.raise_for_status()
            return var, idx, np.frombuffer(blosc.decode(r.content), dtype='<f4').reshape(NLAT, NLON)
        except Exception:
            if attempt == 9:
                raise
            time.sleep(min(60, 5 * (attempt + 1)))

def cos_zenith(dt):
    # NOAA approx solar position
    doy = dt.timetuple().tm_yday
    frac_year = 2 * np.pi / 365 * (doy - 1 + (dt.hour - 12) / 24)
    decl = (0.006918 - 0.399912 * np.cos(frac_year) + 0.070257 * np.sin(frac_year)
            - 0.006758 * np.cos(2 * frac_year) + 0.000907 * np.sin(2 * frac_year)
            - 0.002697 * np.cos(3 * frac_year) + 0.00148 * np.sin(3 * frac_year))
    eqtime = 229.18 * (0.000075 + 0.001868 * np.cos(frac_year) - 0.032077 * np.sin(frac_year)
                       - 0.014615 * np.cos(2 * frac_year) - 0.040849 * np.sin(2 * frac_year))  # minutes
    # hour angle: solar noon at lon where UTC hour + lon/15 + eqtime/60 = 12
    ha = np.radians(15 * (dt.hour + dt.minute / 60 + eqtime / 60 - 12)) + lonrad
    return sinlat * np.sin(decl) + coslat * np.cos(decl) * np.cos(ha)

def samples_for_year(year):
    out = []
    day = datetime.date(year, 1, 1)
    while day.year == year:
        offset = day.timetuple().tm_yday % 12
        for h in range(offset, 24, 12):
            dt = datetime.datetime(year, day.month, day.day, h)
            idx = int((dt - EPOCH).total_seconds() // 3600)
            out.append((dt, idx))
        day += datetime.timedelta(days=1)
    return out

for year in YEARS:
    out_f = f'global_era5_{year}.npz'
    if os.path.exists(out_f):
        print(year, 'done already', flush=True)
        continue
    samples = samples_for_year(year)
    # accumulators: strict, clearish, sun hours; ghi W sum; counts per month
    acc = np.zeros((4, 12, NLAT, NLON), dtype=np.float32)
    counts = np.zeros(12, dtype=np.int32)
    part_f = f'global_era5_{year}_partial.npz'
    done_idx = set()
    if os.path.exists(part_f):
        p = np.load(part_f); acc = p['acc']; counts = p['counts']
        done_idx = set(p['done_idx'].tolist())
        samples = [(dt, idx) for dt, idx in samples if idx not in done_idx]
        print(year, 'resuming,', len(samples), 'samples left', flush=True)
    jobs = [(v, idx) for dt, idx in samples for v in VARS]
    by_idx = {idx: dt for dt, idx in samples}
    pending = {}
    t0 = time.time(); done = 0
    with ThreadPoolExecutor(32) as ex:
      for bstart in range(0, len(jobs), 192):  # batches: futures retain results, don't hold all
        futs = {ex.submit(fetch, j): j for j in jobs[bstart:bstart+192]}
        for fut in as_completed(futs):
              var, idx, arr = fut.result()
              pending.setdefault(idx, {})[var] = arr
              if len(pending[idx]) < len(VARS):
                  continue
              d = pending.pop(idx)
              dt = by_idx[idx]; m = dt.month - 1
              ssrd = d[VARS[0]] / 3600; ssc = d[VARS[1]] / 3600
              fdir = d[VARS[2]] / 3600; fdc = d[VARS[3]] / 3600
              cz = cos_zenith(dt)
              sun_up = cz > 0
              csi = np.where(ssc > 20, ssrd / np.maximum(ssc, 1), 0)
              acc[0, m] += ((csi > 0.90) & sun_up) * 12
              acc[1, m] += ((csi > 0.82) & sun_up) * 12
              dirr = np.where(fdc > 20, fdir / np.maximum(fdc, 1), 0)
              acc[2, m] += ((dirr > 0.50) & sun_up) * 12
              acc[3, m] += np.maximum(ssrd, 0)
              counts[m] += 1
              done_idx.add(idx)
              done += 1
              if done % 200 == 0:
                  print(year, done, '/', len(samples), round(time.time() - t0), 's', flush=True)
        np.savez(part_f + '.tmp.npz', acc=acc, counts=counts,
                 done_idx=np.array(sorted(done_idx)))
        os.replace(part_f + '.tmp.npz', part_f)
        print(year, 'checkpoint', done, '/', len(samples), flush=True)
    np.savez_compressed(out_f, acc=acc, counts=counts)
    if os.path.exists(part_f):
        os.remove(part_f)
    print(year, 'DONE', round(time.time() - t0), 's counts', counts.tolist(), flush=True)
print('ALL DONE', flush=True)
