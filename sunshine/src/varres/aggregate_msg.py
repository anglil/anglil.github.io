#!/usr/bin/env python3
"""Native-resolution MSG/Meteosat NSRDB sunshine aggregation, 2020-2022.
v2 (parent decision 2026-12-20): HSDS 503 throttling on shared key ->
1-2 workers, LARGE hyperslabs: gid blocks 50k, one fancy-index request
per var+year+block (732 sampled rows x 50k = 36.6M values), 60s+
backoff on 503, recursive row-split only after repeated failure.
PAUSED until CONUS pull completes (parent priority).

Sampling: 2/day 12h apart, UTC offset rotating +1h/day (offset=doy%12),
weight 12h, month by UTC date, 2192 samples/pixel over 2020-2022.
Metrics/month: strict=cloud_type==0 & zenith<90;
clearish=0<=cloud_type<=1 & zenith<90; sun=dni>120; ghi mean W/m2.
Zenith astronomical (NOAA approx as aggregate_global.py).
Checkpoint varres/msg_blocks/block_{g0:07d}.npz, resumable.
Usage: aggregate_msg.py [workers=2] [block=50000] [max_blocks]
"""
import os, sys, time, json, random, datetime, calendar
import numpy as np
from concurrent.futures import ProcessPoolExecutor, as_completed

os.chdir(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
YEARS = [2020, 2021, 2022]
N = 2693287
WORKERS = int(sys.argv[1]) if len(sys.argv) > 1 else 2
BLOCK = int(sys.argv[2]) if len(sys.argv) > 2 else 50000
MAX_BLOCKS = int(sys.argv[3]) if len(sys.argv) > 3 else 10 ** 9
BLOCKDIR = 'varres/msg_blocks'
os.makedirs(BLOCKDIR, exist_ok=True)
LAT = np.load('varres/msg_meta_lat.npy', mmap_mode='r')
LON = np.load('varres/msg_meta_lon.npy', mmap_mode='r')


def solar(dt):
    doy = dt.timetuple().tm_yday
    frac = 2 * np.pi / 365 * (doy - 1 + (dt.hour - 12) / 24)
    decl = (0.006918 - 0.399912 * np.cos(frac) + 0.070257 * np.sin(frac)
            - 0.006758 * np.cos(2 * frac) + 0.000907 * np.sin(2 * frac)
            - 0.002697 * np.cos(3 * frac) + 0.00148 * np.sin(3 * frac))
    eqtime = 229.18 * (0.000075 + 0.001868 * np.cos(frac) - 0.032077 * np.sin(frac)
                       - 0.014615 * np.cos(2 * frac) - 0.040849 * np.sin(2 * frac))
    return np.sin(decl), np.cos(decl), np.radians(15 * (dt.hour + eqtime / 60 - 12))


def samples_for_year(year):
    idx, months, sd, cd, ha = [], [], [], [], []
    day = datetime.date(year, 1, 1)
    while day.year == year:
        doy = day.timetuple().tm_yday; off = doy % 12; d = doy - 1
        for h in (off, off + 12):
            idx.append(d * 96 + h * 4); months.append(day.month - 1)
            s, c, hh = solar(datetime.datetime(year, day.month, day.day, h))
            sd.append(s); cd.append(c); ha.append(hh)
        day += datetime.timedelta(days=1)
    return (np.array(idx), np.array(months), np.array(sd, np.float32),
            np.array(cd, np.float32), np.array(ha, np.float32))


SAMPLES = {y: samples_for_year(y) for y in YEARS}
COUNTS = np.zeros(12, dtype=np.int64)
for y in YEARS:
    for m in SAMPLES[y][1]:
        COUNTS[m] += 1
assert COUNTS.sum() == 2192, COUNTS


def pull_rows(f, var, idx, g0, g1, stats, depth=0):
    """One fancy-index request for rows idx; 60s+ backoff, split on repeat failure."""
    last = None
    for attempt in range(6):
        try:
            a = f[var][idx.tolist(), g0:g1]
            stats['requests'] += 1; stats['bytes'] += a.nbytes
            stats['retries'] += attempt
            return a
        except Exception as e:
            last = e; stats['failures'] += 1
            wait = min(300, 60 * (1.5 ** attempt)) + random.random() * 15
            print(var, g0, 'rows', len(idx), 'attempt', attempt,
                  type(e).__name__, str(e)[:100], 'sleep', round(wait), flush=True)
            time.sleep(wait)
    if len(idx) > 61:
        mid = len(idx) // 2
        print(var, g0, 'splitting rows', len(idx), '->', mid, flush=True)
        return np.vstack([pull_rows(f, var, idx[:mid], g0, g1, stats, depth + 1),
                          pull_rows(f, var, idx[mid:], g0, g1, stats, depth + 1)])
    raise last


def do_block(g0):
    import h5pyd
    g1 = min(N, g0 + BLOCK); n = g1 - g0
    pf = f'{BLOCKDIR}/block_{g0:07d}.npz'
    if os.path.exists(pf):
        try:
            d = np.load(pf)
            if d['acc'].shape == (4, 12, n) and int(d['g1']) == g1:
                return g0, 'skip', 0, 0, 0, 0
        except Exception:
            pass
    t0 = time.time()
    acc = np.zeros((4, 12, n))
    diag = {}; stats = {'requests': 0, 'failures': 0, 'retries': 0, 'bytes': 0}
    lat = np.asarray(LAT[g0:g1], np.float32); lon = np.asarray(LON[g0:g1], np.float32)
    sinlat = np.sin(np.radians(lat)); coslat = np.cos(np.radians(lat))
    lonrad = np.radians(lon)
    for var in ('cloud_type', 'dni', 'ghi'):
        dg = {'min': 10 ** 9, 'max': -10 ** 9, 'gt2000': 0, 'neg15': 0, 'total': 0}
        for year in YEARS:
            idx, months, sd, cd, ha = SAMPLES[year]
            with h5pyd.File(f'/nrel/nsrdb/msg/v1.0.0/msg_{year}.h5') as f:
                a = pull_rows(f, var, idx, g0, g1, stats)
            assert a.shape == (len(idx), n), (var, year, a.shape)
            dg['min'] = min(dg['min'], int(a.min())); dg['max'] = max(dg['max'], int(a.max()))
            dg['total'] += a.size
            if var == 'cloud_type':
                dg['neg15'] += int((a == -15).sum())
                for r0 in range(0, len(idx), 61):
                    r1 = min(len(idx), r0 + 61)
                    cosz = (sd[r0:r1, None] * sinlat[None, :]
                            + cd[r0:r1, None] * coslat[None, :]
                            * np.cos(ha[r0:r1, None] + lonrad[None, :]))
                    up = cosz > 0
                    strict = (a[r0:r1] == 0) & up
                    clearish = (a[r0:r1] >= 0) & (a[r0:r1] <= 1) & up
                    for m in range(12):
                        rows = months[r0:r1] == m
                        if rows.any():
                            acc[0, m] += strict[rows].sum(axis=0) * 12
                            acc[1, m] += clearish[rows].sum(axis=0) * 12
            elif var == 'dni':
                dg['gt2000'] += int((a > 2000).sum())
                sun = a > 120
                for m in range(12):
                    acc[2, m] += sun[months == m].sum(axis=0) * 12
            else:
                dg['gt2000'] += int((a > 2000).sum())
                for m in range(12):
                    acc[3, m] += a[months == m].sum(axis=0, dtype=np.float64)
            del a
        diag[var] = dg
    np.savez(pf + '.tmp.npz', acc=acc.astype(np.float32), counts=COUNTS,
             diag=json.dumps(diag), stats=json.dumps(stats), g0=g0, g1=g1)
    os.replace(pf + '.tmp.npz', pf)
    return (g0, 'done', round(time.time() - t0, 1), stats['bytes'],
            stats['failures'], stats['retries'])


if __name__ == '__main__':
    blocks = list(range(0, N, BLOCK))[:MAX_BLOCKS]
    print('blocks', len(blocks), 'block_size', BLOCK, 'workers', WORKERS,
          'counts/month', COUNTS.tolist(), flush=True)
    t0 = time.time(); done = 0; tot_bytes = 0; tot_fail = 0; tot_retry = 0
    with ProcessPoolExecutor(WORKERS) as ex:
        futs = {ex.submit(do_block, g0): g0 for g0 in blocks}
        for fut in as_completed(futs):
            try:
                g0, status, secs, nbytes, fails, retries = fut.result()
            except Exception as e:
                print('BLOCK FAILED', futs[fut], type(e).__name__, str(e)[:200], flush=True)
                continue
            done += 1; tot_bytes += nbytes; tot_fail += fails; tot_retry += retries
            el = time.time() - t0
            print(f'{done}/{len(blocks)} block {g0} {status} {secs}s elapsed {el:.0f}s '
                  f'agg {tot_bytes/1e6/max(el,1):.2f} MB/s fail {tot_fail} '
                  f'retry {tot_retry}', flush=True)
    print('ALL DONE', done, '/', len(blocks), round(time.time() - t0), 's MB',
          round(tot_bytes / 1e6, 1), 'failures', tot_fail, 'retries', tot_retry, flush=True)
