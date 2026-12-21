#!/usr/bin/env python3
"""MSG lattice pull via selected lon-column intervals (CONUS-proven pattern;
2D fancy/point selections unsupported or far slower in h5pyd/HSDS).

Lattice: native 4km pixels on 0.12deg grid, 299,250 px
(varres/msg_lattice.npz). Gid order is lon columns; pull each selected
column (706 cols, lon residue 0.06) as contiguous gid interval
(fancy sample rows x interval), extract lattice pixels in memory.
Waste 3.0x pulled vs kept values. Samples 2/day rotating offset=doy%12,
cloud_type+dni (strict/clearish/sun; ghi modeled at finalize).
Work units are (column-block, year), submitted year-first (2020 all
blocks, then 2021, then 2022) so a complete year ships even if later
years are cut. Checkpoint varres/msg_blocks_lattice/block_{bi:03d}_{year}.npz
counts uint16 (3,12,W) over contiguous lattice range [i0,i1), resumable.
Usage: pull_msg_lattice.py [workers=2] [cols_per_block=20] [years=2020,2021,2022]
"""
import os, sys, time, json, random, datetime
import numpy as np
from concurrent.futures import ProcessPoolExecutor, as_completed

os.chdir(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
WORKERS = int(sys.argv[1]) if len(sys.argv) > 1 else 2
COLS_PER_BLOCK = int(sys.argv[2]) if len(sys.argv) > 2 else 20
YEARS = [int(y) for y in (sys.argv[3].split(',') if len(sys.argv) > 3
                          else ['2020', '2021', '2022'])]
BLOCKDIR = 'varres/msg_blocks_lattice'
os.makedirs(BLOCKDIR, exist_ok=True)

LAT_ALL = np.load('varres/msg_meta_lat.npy'); LON_ALL = np.load('varres/msg_meta_lon.npy')
_lat = np.load('varres/msg_lattice.npz')
IDX, LAT, LON = _lat['idx'], _lat['lat'], _lat['lon']
N = len(IDX)
# selected lon columns as gid intervals containing lattice pixels
chg = np.where(np.diff(LON_ALL) != 0)[0] + 1
_starts = np.concatenate([[0], chg]); _ends = np.concatenate([chg, [len(LON_ALL)]])
_mlon = np.round((LON_ALL + 0.02) / 0.04).astype(np.int64)
COLS = []
for s, e in zip(_starts, _ends):
    if _mlon[s] % 3 != 2:
        continue
    keep = np.where((IDX >= s) & (IDX < e))[0]  # lattice positions
    if len(keep):
        COLS.append((int(s), int(e), int(keep[0]), int(keep[-1]) + 1))
assert sum(c[3] - c[2] for c in COLS) == N
BLOCKS = [COLS[i:i + COLS_PER_BLOCK] for i in range(0, len(COLS), COLS_PER_BLOCK)]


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
    return (idx, np.array(months), np.array(sd, np.float32),
            np.array(cd, np.float32), np.array(ha, np.float32))


SAMPLES = {y: samples_for_year(y) for y in YEARS}


def fetch(f, var, rows, s, e, stats):
    last = None
    for attempt in range(12):
        try:
            a = f[var][rows, s:e]
            stats['requests'] += 1; stats['bytes'] += a.nbytes
            stats['values'] += a.size; stats['retries'] += attempt
            return a
        except Exception as ex:
            last = ex; stats['failures'] += 1
            wait = min(300, 60 * (1.5 ** attempt)) + random.random() * 15
            print(var, s, e, 'attempt', attempt, type(ex).__name__,
                  str(ex)[:100], 'sleep', round(wait), flush=True)
            time.sleep(wait)
    raise last


def do_unit(args):
    import h5pyd
    bi, year = args
    cols = BLOCKS[bi]
    i0, i1 = cols[0][2], cols[-1][3]
    pf = f'{BLOCKDIR}/block_{bi:03d}_{year}.npz'
    if os.path.exists(pf):
        try:
            d = np.load(pf)
            if d['counts'].shape == (3, 12, i1 - i0):
                return bi, year, 'skip', 0, 0, 0
        except Exception:
            pass
    t0 = time.time()
    counts = np.zeros((3, 12, i1 - i0), dtype=np.int32)
    rows, months, sd, cd, ha = SAMPLES[year]
    n_samp = np.array([(months == m).sum() for m in range(12)], dtype=np.int32)
    diag = {'cloud_type': {'min': 10 ** 9, 'max': -10 ** 9, 'neg15': 0, 'total': 0},
            'dni': {'min': 10 ** 9, 'max': -10 ** 9, 'gt2000': 0, 'total': 0}}
    stats = {'requests': 0, 'failures': 0, 'retries': 0, 'bytes': 0, 'values': 0}
    with h5pyd.File(f'/nrel/nsrdb/msg/v1.0.0/msg_{year}.h5') as f:
        for s, e, k0, k1 in cols:
            keep_local = IDX[k0:k1] - s  # positions within interval
            lat = LAT[k0:k1].astype(np.float32); lon = LON[k0:k1].astype(np.float32)
            sinlat = np.sin(np.radians(lat)); coslat = np.cos(np.radians(lat))
            lonrad = np.radians(lon)
            ct = fetch(f, 'cloud_type', rows, s, e, stats)[:, keep_local]
            dg = diag['cloud_type']
            dg['min'] = min(dg['min'], int(ct.min())); dg['max'] = max(dg['max'], int(ct.max()))
            dg['neg15'] += int((ct == -15).sum()); dg['total'] += ct.size
            for r0 in range(0, len(rows), 61):
                r1 = min(len(rows), r0 + 61)
                cosz = (sd[r0:r1, None] * sinlat[None, :]
                        + cd[r0:r1, None] * coslat[None, :]
                        * np.cos(ha[r0:r1, None] + lonrad[None, :]))
                up = cosz > 0
                strict = (ct[r0:r1] == 0) & up
                clearish = (ct[r0:r1] >= 0) & (ct[r0:r1] <= 1) & up
                for m in range(12):
                    sel = months[r0:r1] == m
                    if sel.any():
                        counts[0, m, k0 - i0:k1 - i0] += strict[sel].sum(axis=0)
                        counts[1, m, k0 - i0:k1 - i0] += clearish[sel].sum(axis=0)
            del ct
            dni = fetch(f, 'dni', rows, s, e, stats)[:, keep_local]
            dg = diag['dni']
            dg['min'] = min(dg['min'], int(dni.min())); dg['max'] = max(dg['max'], int(dni.max()))
            dg['gt2000'] += int((dni > 2000).sum()); dg['total'] += dni.size
            sun = dni > 120
            for m in range(12):
                counts[2, m, k0 - i0:k1 - i0] = sun[months == m].sum(axis=0)
            del dni, sun
    np.savez(pf + '.tmp.npz', counts=counts, n_samp=n_samp, year=year,
             i0=i0, i1=i1, diag=json.dumps(diag), stats=json.dumps(stats),
             elapsed=time.time() - t0)
    os.replace(pf + '.tmp.npz', pf)
    return bi, year, 'done', round(time.time() - t0, 1), stats['failures'], stats['values']


if __name__ == '__main__':
    units = [(bi, y) for y in YEARS for bi in range(len(BLOCKS))]
    print('lattice', N, 'cols', len(COLS), 'blocks', len(BLOCKS),
          'units', len(units), 'workers', WORKERS, 'years', YEARS, flush=True)
    t0 = time.time(); done = 0; tot_f = 0; tot_v = 0
    with ProcessPoolExecutor(WORKERS) as ex:
        futs = {ex.submit(do_unit, u): u for u in units}
        for fut in as_completed(futs):
            try:
                bi, year, status, secs, fails, values = fut.result()
            except Exception as e:
                print('UNIT FAILED', futs[fut], type(e).__name__, str(e)[:200], flush=True)
                continue
            done += 1; tot_f += fails; tot_v += values
            el = time.time() - t0
            print(f'{done}/{len(units)} block {bi} {year} {status} {secs}s '
                  f'elapsed {el:.0f}s agg {tot_v/max(el,1)/1e6:.3f} Mval/s '
                  f'fails {tot_f}', flush=True)
    print('ALL DONE', done, '/', len(units), round(time.time() - t0), 's',
          'values', tot_v, 'failures', tot_f, flush=True)
