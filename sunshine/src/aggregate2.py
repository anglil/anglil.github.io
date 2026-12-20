#!/usr/bin/env python3
"""NSRDB aggregation with process pool, hard timeouts, per-batch checkpoints.
30-min sampling (STEP=6) of 5-min PSM v4 data, 2019-2025."""
import os, sys, time, calendar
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
    sun = np.zeros((12, s1 - s0)); ghi = np.zeros((12, s1 - s0))
    path = f"/nrel/nsrdb/GOES/conus/v4.0.0/nsrdb_conus_{year}.h5"
    with h5pyd.File(path) as f:
        dni = f['dni'][::STEP, g0:g1]
        for m in range(12):
            sun[m] = (dni[month == m] > 120).sum(axis=0) * 0.5
        del dni
        g = f['ghi'][::STEP, g0:g1].astype(np.float64)
        for m in range(12):
            ghi[m] = g[month == m].sum(axis=0) * 0.5 / 1000
    return s0, s1, sun, ghi

if __name__ == '__main__':
    print(len(sel), 'pixels', len(runs), 'runs', flush=True)
    for year in YEARS:
        out = f'agg_{year}.npz'
        if os.path.exists(out):
            print(year, 'done already', flush=True); continue
        sun = np.zeros((12, len(sel))); ghi = np.zeros((12, len(sel)))
        todo = list(range(len(runs)))
        # resume from partial
        part = f'agg_{year}_partial.npz'
        if os.path.exists(part):
            p = np.load(part); sun, ghi = p['sun'], p['ghi']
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
            deadline = time.time() + 150
            pending = dict(asyncs)
            while pending and time.time() < deadline:
                for i in list(pending):
                    a = pending[i]
                    if a.ready():
                        try:
                            s0, s1, s, g = a.get()
                            sun[:, s0:s1] = s; ghi[:, s0:s1] = g; done.add(i)
                        except Exception as e:
                            print(year, 'run', i, 'failed', type(e).__name__, str(e)[:100], flush=True)
                            failed.append(i)
                        del pending[i]
                if pending:
                    time.sleep(2)
            for i in pending:
                print(year, 'run', i, 'timed out, will retry', flush=True)
                failed.append(i)
            pool.terminate(); pool.join()
            todo = failed + todo
            np.savez_compressed(part, sun=sun, ghi=ghi, done=np.array(sorted(done)))
            print(year, len(done), '/', len(runs), round(time.time() - t), 's', flush=True)
        np.savez_compressed(out, sun=sun, ghi=ghi)
        os.remove(part)
        print(year, 'DONE mean annual sun', round(float(sun.sum(0).mean()), 1), flush=True)
    print('ALL DONE', flush=True)
