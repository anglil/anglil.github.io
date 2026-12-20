#!/usr/bin/env python3
"""Strict clear-sky aggregation from NSRDB PSM v4 cloud_type + solar_zenith_angle.
Same pixels/years/sampling as aggregate2.py: 2km, 2019-2025, 30-min samples (STEP=6) weighted 0.5h.
Variants per month:
  strict0 : cloud_type == 0 (Clear) and zenith < 90 deg  -- slightest cloud disqualifies
  strict85: cloud_type == 0 and zenith < 85 deg
  clearish: cloud_type <= 1 (Clear or Probably Clear) and zenith < 90 deg
cloud_type codes: 0 Clear,1 Probably Clear,2 Fog,3 Water,4 Super-Cooled Water,5 Mixed,
6 Opaque Ice,7 Cirrus,8 Overlapping,9 Overshooting,10 Unknown,11 Dust,12 Smoke,-15 N/A
solar_zenith_angle stored x100.
"""
import os, time, calendar
import numpy as np
import multiprocessing as mp

os.chdir(os.path.dirname(os.path.abspath(__file__)))
YEARS = list(range(2019, 2026))
STEP = 6
d = np.load('pixels.npz')
gid, county = d['gid'], d['county']
sel = np.where(county != '')[0]
sgid = gid[sel]
runs = []
start = 0
for i in range(1, len(sgid) + 1):
    if i == len(sgid) or sgid[i] != sgid[i - 1] + 1:
        runs.append((int(sgid[start]), int(sgid[i - 1]) + 1, start, i))
        start = i

def month_index(year):
    n = 105408 if calendar.isleap(year) else 105120
    mins = np.arange(n) * 5 - 8 * 60
    days = np.floor_divide(mins, 1440)
    mdays = [calendar.monthrange(year, m)[1] for m in range(1, 13)]
    bounds = np.cumsum([0] + mdays)
    return np.clip(np.searchsorted(bounds, days, side='right') - 1, 0, 11)

def fetch(args):
    year, run = args
    import h5pyd
    g0, g1, s0, s1 = run
    month = month_index(year)[::STEP]
    out = np.zeros((3, 12, s1 - s0))
    path = f"/nrel/nsrdb/GOES/conus/v4.0.0/nsrdb_conus_{year}.h5"
    with h5pyd.File(path) as f:
        ct = f['cloud_type'][::STEP, g0:g1]
        zen = f['solar_zenith_angle'][::STEP, g0:g1].astype(np.float32) / 100.0
    masks = [(ct == 0) & (zen < 90), (ct == 0) & (zen < 85), (ct <= 1) & (ct >= 0) & (zen < 90)]
    for v, mask in enumerate(masks):
        for m in range(12):
            out[v, m] = mask[month == m].sum(axis=0) * 0.5
    return s0, s1, out

if __name__ == '__main__':
    print(len(sel), 'pixels', len(runs), 'runs', flush=True)
    for year in YEARS:
        out_f = f'strict_{year}.npz'
        if os.path.exists(out_f):
            print(year, 'done already', flush=True); continue
        agg = np.zeros((3, 12, len(sel)))
        todo = list(range(len(runs)))
        part = f'strict_{year}_partial.npz'
        if os.path.exists(part):
            p = np.load(part); agg = p['agg']
            todo = [i for i in todo if i not in set(p['done'].tolist())]
            print(year, 'resuming,', len(todo), 'runs left', flush=True)
        done = set(range(len(runs))) - set(todo)
        t = time.time()
        while todo:
            batch, todo = todo[:48], todo[48:]
            pool = mp.get_context('fork').Pool(6)
            asyncs = {i: pool.apply_async(fetch, ((year, runs[i]),)) for i in batch}
            pool.close()
            failed = []
            deadline = time.time() + 240
            pending = dict(asyncs)
            while pending and time.time() < deadline:
                for i in list(pending):
                    a = pending[i]
                    if a.ready():
                        try:
                            s0, s1, o = a.get()
                            agg[:, :, s0:s1] = o; done.add(i)
                        except Exception as e:
                            print(year, 'run', i, 'failed', type(e).__name__, str(e)[:120], flush=True)
                            failed.append(i)
                        del pending[i]
                if pending:
                    time.sleep(2)
            for i in pending:
                print(year, 'run', i, 'timed out, will retry', flush=True)
                failed.append(i)
            pool.terminate(); pool.join()
            todo = failed + todo
            np.savez_compressed(part, agg=agg, done=np.array(sorted(done)))
            print(year, len(done), '/', len(runs), round(time.time() - t), 's', flush=True)
        np.savez_compressed(out_f, agg=agg)
        os.remove(part)
        print(year, 'DONE mean annual strict0/clearish',
              round(float(agg[0].sum(0).mean()), 1), round(float(agg[2].sum(0).mean()), 1), flush=True)
    print('ALL DONE', flush=True)
