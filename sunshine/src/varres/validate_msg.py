#!/usr/bin/env python3
"""Validation for MSG lattice tiles: cities vs wiki/README/ERA5-0.25,
boundary bias vs ERA5 (lattice aggregated to 0.25deg), coverage,
sampling SE (binomial + interannual). Reads msg_clim.npy/msg_counts.npy.
Writes varres/msg_validation.json."""
import os, json
import numpy as np

os.chdir(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
lat_d = np.load('varres/msg_lattice.npz')
LAT, LON, COUNTRY = lat_d['lat'], lat_d['lon'], lat_d['country']
N = len(LAT)
clim = np.load('varres/msg_clim.npy')          # 48 x N
counts = np.load('varres/msg_counts.npy')      # ny,3,12,N
meta = json.load(open('varres/msg_counts_meta.json'))
years, n_samp = meta['years'], np.array(meta['n_samp'])  # ny x 12
era5 = np.load('global_clim_025.npy', mmap_mode='r')
MDAYS = np.array([31, 28.25, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31])

CITIES = {  # lat, lon, wiki_sun, readme05_sun, readme05_strict
    'London': (51.51, -0.13, 1674.8, 1735, 992),
    'Paris': (48.86, 2.35, 1717.0, None, None),
    'Berlin': (52.52, 13.41, 1758.6, None, None),
    'Madrid': (40.42, -3.70, 2744.0, 2966, 2263),
    'Rome': (41.90, 12.50, 2723.9, 3207, 2354),
    'Cairo': (30.04, 31.24, 3451.0, 3712, 3142),
    'Istanbul': (41.01, 28.98, 2180.7, None, None),
    'Ashgabat': (37.95, 58.38, 2652.8, None, None),  # wiki table NOAA 1961-1990
}

def annual(m):  # 4x12
    return [float(m[mi].sum()) for mi in range(3)] + [float(np.average(m[3], weights=MDAYS))]

out = {'years': years, 'cities': {}}
for name, (clat, clon, wiki, r_sun, r_strict) in CITIES.items():
    d2 = (LAT - clat) ** 2 + ((LON - clon) * np.cos(np.radians(clat))) ** 2
    idx = int(np.argmin(d2))
    m = clim[:, idx].reshape(4, 12).astype(np.float64); ann = annual(m)
    i = min(719, max(0, int((90 - clat) / 0.25))); j = min(1439, max(0, int((clon + 180) / 0.25)))
    eann = annual(np.asarray(era5[:, :, i, j], dtype=np.float64))
    rec = {'city_lat': clat, 'city_lon': clon, 'pixel_lat': float(LAT[idx]),
           'pixel_lon': float(LON[idx]), 'pixel_country': COUNTRY[idx].decode(errors='ignore'),
           'dist_deg': round(float(np.sqrt(d2[idx])), 3),
           'msg_strict_h': round(ann[0]), 'msg_clearish_h': round(ann[1]),
           'msg_sun_h': round(ann[2]), 'msg_ghi_kwh_day_modeled': round(ann[3], 2),
           'msg_monthly_strict_h': [round(float(x)) for x in m[0]],
           'msg_monthly_sun_h': [round(float(x)) for x in m[2]],
           'wiki_sun_h': wiki, 'readme05_sun_h': r_sun, 'readme05_strict_h': r_strict,
           'era5_025_strict_h': round(eann[0]), 'era5_025_clearish_h': round(eann[1]),
           'era5_025_sun_h': round(eann[2]), 'era5_025_ghi_kwh_day': round(eann[3], 2)}
    if wiki:
        rec['msg_sun_vs_wiki_pct'] = round(100 * (ann[2] / wiki - 1), 1)
    out['cities'][name] = rec
    print(name, rec)

# coverage (lattice + full domain from meta stats)
vals, cnts = np.unique(COUNTRY, return_counts=True)
countries = {v.decode(errors='ignore'): int(c) for v, c in sorted(zip(vals, cnts), key=lambda x: -x[1])}
def px(i):
    return {'lat': float(LAT[i]), 'lon': float(LON[i]),
            'country': COUNTRY[i].decode(errors='ignore')}
out['coverage'] = {
    'lattice_bbox': {'lat_min': float(LAT.min()), 'lat_max': float(LAT.max()),
                     'lon_min': float(LON.min()), 'lon_max': float(LON.max())},
    'easternmost': px(int(np.argmax(LON))), 'northernmost': px(int(np.argmax(LAT))),
    'westernmost': px(int(np.argmin(LON))), 'southernmost': px(int(np.argmin(LAT))),
    'n_countries_lattice': len(countries), 'countries_lattice': countries,
    'turkmenistan_lattice_px': countries.get('Turkmenistan', 0),
    'turkey_lattice_px': countries.get('Turkey', 0),
    'note': 'Full MSG domain bbox lat -54.67..59.97 lon -25.34..64.22 (2,693,287 px); '
            'lattice subset thereof. Eastern TKM >64.22E outside domain; '
            'north of 59.97N outside domain.'}
print('coverage', {k: v for k, v in out['coverage'].items() if k != 'countries_lattice'})

# boundary bias vs ERA5 0.25 (lattice mean per cell; ghi excluded: modeled from ERA5)
annual_px = np.stack([clim[mi * 12:(mi + 1) * 12].sum(axis=0) for mi in range(3)])
ci = np.clip(((90 - LAT) / 0.25).astype(np.int32), 0, 719)
cj = np.clip(((LON + 180) / 0.25).astype(np.int32), 0, 1439)
cell = ci.astype(np.int64) * 1440 + cj
ccount = np.bincount(cell, minlength=720 * 1440)
cell_lat = 89.875 - 0.25 * (np.arange(720 * 1440) // 1440)
def bias(mask):
    res = {}
    for mi, name in enumerate(['strict', 'clearish', 'sun']):
        s = np.bincount(cell, weights=annual_px[mi].astype(np.float64), minlength=720 * 1440)
        fine = np.zeros(720 * 1440); fine[ccount > 0] = s[ccount > 0] / ccount[ccount > 0]
        e = np.asarray(era5[mi]).sum(axis=0).ravel()
        d = fine[mask] - e[mask]
        res[name] = {'n_cells': int(mask.sum()),
                     'bias_msg_minus_era5_h': round(float(d.mean()), 1),
                     'median_bias_h': round(float(np.median(d)), 1),
                     'mae_h': round(float(np.abs(d).mean()), 1),
                     'rmse_h': round(float(np.sqrt((d ** 2).mean())), 1),
                     'corr': round(float(np.corrcoef(fine[mask], e[mask])[0, 1]), 4),
                     'msg_mean_h': round(float(fine[mask].mean()), 1),
                     'era5_mean_h': round(float(e[mask].mean()), 1)}
    return res
out['boundary_vs_era5_025'] = {
    'note': 'Lattice pixels (~4-5 per 0.25deg cell) averaged per ERA5 band; ERA5 cell '
            'is full-cell incl ocean fraction, coastal mismatch by construction. '
            'GHI excluded (modeled from ERA5).',
    'cells_ge3px': bias(ccount >= 3),
    'cells_ge3px_lat_ge35': bias((ccount >= 3) & (cell_lat >= 35)),
    'cells_ge3px_lat_lt35': bias((ccount >= 3) & (cell_lat < 35))}
print(json.dumps(out['boundary_vs_era5_025'], indent=1))

# sampling SE: binomial (per month) + interannual
ny = len(years)
se = {}
tot_samp = n_samp.sum(axis=0)  # per month over years
for mi, name in enumerate(['strict', 'clearish', 'sun']):
    cnt_m = counts[:, mi].sum(axis=0).astype(np.float64)     # 12 x N
    p = cnt_m / tot_samp[:, None]
    var_m = (12.0 / ny) ** 2 * tot_samp[:, None] * p * (1 - p)  # monthly hours var
    se_annual_binom = np.sqrt(var_m.sum(axis=0))
    yearly_annual = counts[:, mi].sum(axis=1) * 12.0         # ny x N
    se_inter = (yearly_annual.std(axis=0, ddof=1) / np.sqrt(ny)
                if ny > 1 else np.full(N, np.nan))
    se[name] = {
        'binomial_se_annual_h_mean': round(float(se_annual_binom.mean()), 1),
        'binomial_se_annual_h_median': round(float(np.median(se_annual_binom)), 1),
        'binomial_se_monthly_h_mean': round(float(np.sqrt(var_m).mean()), 1),
        'interannual_se_annual_h_mean': round(float(np.nanmean(se_inter)), 1),
        'interannual_se_annual_h_median': round(float(np.nanmedian(se_inter)), 1),
        'samples_per_pixel': int(tot_samp.sum())}
out['sampling_se'] = {
    'method': 'Binomial per month (independent-sample approx, optimistic under '
              'temporal correlation) + interannual SD/sqrt(nyears) of yearly annual '
              'hours (includes weather variability).',
    'metrics': se}
print('sampling_se', se)
json.dump(out, open('varres/msg_validation.json', 'w'), indent=1)
print('written varres/msg_validation.json')
