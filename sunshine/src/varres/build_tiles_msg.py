#!/usr/bin/env python3
"""Build MSG lattice tiles: tile_deg=2.4, cells=20, res=0.12deg.
Native 4km MSG pixels sampled on 0.12deg lattice (299,250 px);
strict/clearish/sun native (cloud_type+dni, 2/day rotating, 2020-2022
unless scope cut); GHI planes modeled: ERA5 0.25deg ghi clim x
TerraClimate ratio R^0.11 (varres/ratio_01.npz, 0.1deg monthly).
Encoding: 48 uint8 metric-major [strict,clearish,sun,ghi]x12mo x20x20,
rows north->south, centers tx*2.4+(c+0.5)*0.12 / ty*2.4+2.4-(r+0.5)*0.12,
nearest-cell, duplicates averaged, missing 255, hours q=min(254,round(h/2)),
ghi q=min(254,round(ghi/0.04)), west-delta mod256/row/plane, gzip9, b64
-> varres/tiles_msg/{tx}_{ty}.b64, tx=floor(lon/2.4), ty=floor(lat/2.4).
Index varres/tiles_msg_index.json. Also saves varres/msg_clim.npy (48,N)."""
import os, json, gzip, base64, glob, time
import numpy as np

os.chdir(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
lat_d = np.load('varres/msg_lattice.npz')
LAT, LON = lat_d['lat'], lat_d['lon']
N = len(LAT)

# --- assemble counts from lattice block-year checkpoints ---
# Use only years with complete lattice coverage.
by_year = {}
for pf in sorted(glob.glob('varres/msg_blocks_lattice/block_*.npz')):
    d = np.load(pf)
    by_year.setdefault(int(d['year']), []).append((pf, d))
years = []
for y in sorted(by_year):
    cov = np.zeros(N, bool)
    for pf, d in by_year[y]:
        cov[int(d['i0']):int(d['i1'])] = True
    print('year', y, 'coverage', int(cov.sum()), '/', N)
    if cov.all():
        years.append(y)
assert years, 'no complete year'
counts = np.zeros((len(years), 3, 12, N), dtype=np.int32)
n_samp = np.zeros((len(years), 12), dtype=np.int32)
diag_tot = {}; pull_tot = {'requests': 0, 'failures': 0, 'retries': 0, 'bytes': 0, 'values': 0}
nblocks = 0
for yi, y in enumerate(years):
    for pf, d in by_year[y]:
        i0, i1 = int(d['i0']), int(d['i1'])
        counts[yi, :, :, i0:i1] = d['counts']
        n_samp[yi] = d['n_samp']
        dg = json.loads(str(d['diag'])); st = json.loads(str(d['stats']))
        for v in dg:
            t = diag_tot.setdefault(v, {'min': 10 ** 9, 'max': -10 ** 9, 'gt2000': 0,
                                        'neg15': 0, 'total': 0})
            t['min'] = min(t['min'], dg[v]['min']); t['max'] = max(t['max'], dg[v]['max'])
            t['gt2000'] += dg[v].get('gt2000', 0); t['neg15'] += dg[v].get('neg15', 0)
            t['total'] += dg[v]['total']
        for k in pull_tot:
            pull_tot[k] += st.get(k, 0)
        nblocks += 1
ny = len(years)
print('blocks', nblocks, 'years', years, 'diag', diag_tot, 'pull', pull_tot, flush=True)

clim = np.empty((48, N), dtype=np.float32)
for mi in range(3):  # monthly hours: counts * 12h / nyears
    clim[mi * 12:(mi + 1) * 12] = counts[:, mi].sum(axis=0) * 12.0 / ny

# --- GHI fill: ERA5 0.25 ghi x R^0.11 ---
era5 = np.load('global_clim_025.npy', mmap_mode='r')  # 4,12,720,1440
ei = np.clip(((90 - LAT) / 0.25).astype(np.int32), 0, 719)
ej = np.clip(((LON + 180) / 0.25).astype(np.int32), 0, 1439)
if not os.path.exists('varres/ratio_01_R.npy'):
    R = np.load('varres/ratio_01.npz')['R']
    np.save('varres/ratio_01_R.npy', R); del R
R = np.load('varres/ratio_01_R.npy', mmap_mode='r')  # 12,1800,3600 north->south
ri = np.clip(((90 - LAT) / 0.1).astype(np.int32), 0, 1799)
rj = np.clip(((LON + 180) / 0.1).astype(np.int32), 0, 3599)
for m in range(12):
    ratio = np.asarray(R[m, ri, rj], dtype=np.float64)
    ratio = np.where(np.isfinite(ratio) & (ratio > 0), ratio, 1.0)  # NaN off-land -> neutral
    clim[36 + m] = np.asarray(era5[3, m, ei, ej]) * ratio ** 0.11
assert np.isfinite(clim).all()
np.save('varres/msg_clim.npy', clim)
np.save('varres/msg_counts.npy', counts)  # per-year counts for SE/validation
json.dump({'years': years, 'n_samp': n_samp.tolist()},
          open('varres/msg_counts_meta.json', 'w'))

# --- tiles ---
tx = np.floor(LON / 2.4).astype(np.int32); ty = np.floor(LAT / 2.4).astype(np.int32)
c = np.clip(np.floor((LON - 2.4 * tx) / 0.12), 0, 19).astype(np.int32)
r = np.clip(19 - np.floor((LAT - 2.4 * ty) / 0.12), 0, 19).astype(np.int32)
cell = r * 20 + c
key = (ty + 40) * 100 + (tx + 80)
order = np.argsort(key, kind='stable'); ks = key[order]
bounds = np.flatnonzero(np.r_[True, ks[1:] != ks[:-1], True])
os.makedirs('varres/tiles_msg', exist_ok=True)
tiles = []; total_b64 = 0; total_valid = 0; dup_cells = 0; max_dup = 0
t0 = time.time()
for bi in range(len(bounds) - 1):
    idx = order[bounds[bi]:bounds[bi + 1]]
    txx, tyy = int(tx[idx[0]]), int(ty[idx[0]])
    cnt = np.bincount(cell[idx], minlength=400)
    vals = clim[:, idx].astype(np.float64)
    sums = np.stack([np.bincount(cell[idx], weights=vals[p], minlength=400)
                     for p in range(48)])
    valid = cnt > 0
    mean = np.zeros((48, 400)); mean[:, valid] = sums[:, valid] / cnt[valid]
    q = np.full((48, 20, 20), 255, dtype=np.uint8)
    qv = np.empty((48, int(valid.sum())), dtype=np.uint8)
    qv[:36] = np.minimum(254, np.round(mean[:36, valid] / 2)).astype(np.uint8)
    qv[36:] = np.minimum(254, np.round(mean[36:, valid] / 0.04)).astype(np.uint8)
    q.reshape(48, 400)[:, valid] = qv
    enc = q.copy()
    enc[:, :, 1:] = ((q[:, :, 1:].astype(np.int16) - q[:, :, :-1].astype(np.int16)) % 256).astype(np.uint8)
    assert ((np.cumsum(enc.astype(np.int32), axis=2) % 256).astype(np.uint8) == q).all()
    b64 = base64.b64encode(gzip.compress(enc.tobytes(), compresslevel=9)).decode()
    open(f'varres/tiles_msg/{txx}_{tyy}.b64', 'w').write(b64)
    tiles.append([txx, tyy, int(valid.sum())])
    total_b64 += len(b64); total_valid += int(valid.sum())
    dup_cells += int((cnt > 1).sum()); max_dup = max(max_dup, int(cnt.max()))
tiles.sort(key=lambda t: (t[1], t[0]))
print('tiles', len(tiles), 'valid', total_valid, 'b64 MB', round(total_b64 / 1e6, 2),
      'dup', dup_cells, 'maxdup', max_dup, round(time.time() - t0, 1), 's', flush=True)

MDAYS = [31, 28.25, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
annual = np.stack([clim[mi * 12:(mi + 1) * 12].sum(axis=0) for mi in range(3)] +
                  [np.average(clim[36:48], axis=0, weights=MDAYS)])
stats = {'n_lattice_pixels': N, 'n_blocks': nblocks, 'pull': pull_tot, 'diag': diag_tot,
         'bbox': {'lat_min': float(LAT.min()), 'lat_max': float(LAT.max()),
                  'lon_min': float(LON.min()), 'lon_max': float(LON.max())},
         'tile_count': len(tiles), 'valid_cells': total_valid,
         'total_b64_bytes': total_b64, 'dup_cells': dup_cells, 'max_dup': max_dup,
         'tx_range': [min(t[0] for t in tiles), max(t[0] for t in tiles)],
         'ty_range': [min(t[1] for t in tiles), max(t[1] for t in tiles)],
         'ghi_method': 'ERA5 0.25deg ghi clim x TerraClimate ratio R^0.11 (modeled, not native MSG)',
         'sampling': '2/day rotating offset=doy%12, weight 12h, month by UTC date'}
for mi, name in enumerate(['strict', 'clearish', 'sun', 'ghi']):
    a = annual[mi]; imax, imin = int(np.argmax(a)), int(np.argmin(a))
    stats[name + '_annual'] = {'mean': round(float(a.mean()), 1),
        'median': round(float(np.median(a)), 1),
        'p5': round(float(np.percentile(a, 5)), 1), 'p95': round(float(np.percentile(a, 95)), 1),
        'max': round(float(a[imax]), 1), 'max_lat': float(LAT[imax]), 'max_lon': float(LON[imax]),
        'min': round(float(a[imin]), 1), 'min_lat': float(LAT[imin]), 'min_lon': float(LON[imin])}
for f, k in [('varres/msg_lattice_stats.json', 'lattice'),
             ('varres/msg_coverage.json', 'coverage_full_domain'),
             ('varres/msg_validation.json', 'validation')]:
    if os.path.exists(f):
        stats[k] = json.load(open(f))
index = {'domain': 'msg',
         'source': 'NSRDB MSG/Meteosat PSM native 4km pixels sampled on 0.12deg lattice; '
                   'ghi modeled ERA5xTerraClimate-ratio^0.11',
         'res_deg': 0.12, 'res_km': 13, 'native_res_km': 4,
         'years': [years[0], years[-1]], 'tile_deg': 2.4, 'cells': 20,
         'tiles': tiles, 'stats': stats}
json.dump(index, open('varres/tiles_msg_index.json', 'w'))
print(json.dumps({k: stats[k] for k in stats if k not in
                  ('lattice', 'coverage_full_domain', 'validation')}, indent=1))
print('index bytes', os.path.getsize('varres/tiles_msg_index.json'))
