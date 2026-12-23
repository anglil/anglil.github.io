#!/usr/bin/env python3
"""Add a daytime vapour-pressure-deficit plane for the coconut criteria.

Runs in CI, where there is network.

Why this variable. The four temperature planes plus diurnal range and
warmest-quarter mean still cannot exclude Geraldton. The loosest rule that
keeps every known coconut site is

    freeze-min >= 3.9 (Miami)      coldest month >= 15.0 (Beihai)
    annual     >= 18.1 (Funchal)   winter+light  >= 27.2 (Zhanjiang)
    diurnal    <= 12.1 (Piura)     warmest qtr   >= 20.5 (Funchal)

and Geraldton (10.2, 15.2, 20.0, 32.0, 11.7, 25.8) clears all six. It is not
dominated by any single site -- it beats a composite of six different sites'
weakest values -- so no threshold on these six can remove it.

What is actually different about Geraldton is atmospheric dryness. Soil water
was deliberately excluded from this model on the assumption of local supply,
but vapour-pressure deficit is not soil water: it is the drying power of the
air. Above roughly 2 kPa a coconut closes its stomata and stops assimilating
however wet its roots are, and sustained high VPD desiccates the spear leaf.
Irrigation cannot offset it. Mediterranean and arid-interior coasts
(Geraldton, Carnarvon, Mexicali) run hot-dry summer air; the equable maritime
sites that do carry coconuts (Funchal, Lima, Canaries, Bermuda) and the humid
tropics (Broome, Darwin, Piura) do not.

VPD is computed at native 10 arc-min resolution from monthly mean daily
maximum temperature and monthly mean vapour pressure, using Tetens:

    es(Tmax) = 0.6108 * exp(17.27 * Tmax / (Tmax + 237.3))   [kPa]
    VPD_m    = max(es(Tmax_m) - vapr_m, 0)

es is evaluated at Tmax, not at the monthly mean, because stomatal closure is
set by the afternoon maximum, not by the daily average.

Outputs, same grid/format as the temperature planes (720x1440, 0.25 deg,
row 0 = 90N, col 0 = 180W), Int16:
  sunshine/coconut_vpd_025_v1.b64   two planes:
    plane 0  mean annual daytime VPD, hundredths of kPa
    plane 1  peak month daytime VPD, hundredths of kPa
"""
import base64
import gzip
import io
import os
import urllib.request
import zipfile

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
SUNSHINE = os.path.dirname(HERE)
ROWS, COLS = 720, 1440
BASE = "https://geodata.ucdavis.edu/climate/worldclim/2_1/base/"
SOURCES = {"tmax": BASE + "wc2.1_10m_tmax.zip", "vapr": BASE + "wc2.1_10m_vapr.zip"}


def _halve_3to2(a, axis):
    a = np.moveaxis(a, axis, 0)
    n = a.shape[0]
    assert n % 3 == 0, n
    g = a.reshape(n // 3, 3, *a.shape[1:])
    lo = (g[:, 0] + g[:, 1] / 2.0) / 1.5
    hi = (g[:, 1] / 2.0 + g[:, 2]) / 1.5
    out = np.stack([lo, hi], axis=1).reshape(2 * (n // 3), *a.shape[1:])
    return np.moveaxis(out, 0, axis)


def regrid_landmean(arr):
    """10 arc-min -> 0.25 deg over valid (land) pixels only."""
    assert arr.shape == (1080, 2160), arr.shape
    valid = ~np.isnan(arr)
    num = _halve_3to2(_halve_3to2(np.where(valid, arr, 0.0), 0), 1)
    den = _halve_3to2(_halve_3to2(valid.astype(np.float64), 0), 1)
    return np.where(den > 1e-9, num / np.maximum(den, 1e-9), np.nan)


def fill_from_nearest_land(grid):
    from scipy import ndimage
    bad = np.isnan(grid)
    if not bad.any():
        return grid
    idx = ndimage.distance_transform_edt(bad, return_distances=False,
                                         return_indices=True)
    return grid[tuple(idx)]


def encode_planes(planes):
    out = bytearray()
    for plane in planes:
        v = np.rint(plane).astype(np.int64)
        res = v.copy()
        res[1:, :] -= v[:-1, :]
        res[:, 1:] -= v[:, :-1]
        res[1:, 1:] += v[:-1, :-1]
        flat = res.ravel()
        zz = (flat << 1) ^ (flat >> 63)
        for n in zz.tolist():
            while True:
                b = n & 127
                n >>= 7
                if n:
                    out.append(b | 128)
                else:
                    out.append(b)
                    break
    return bytes(out)


def fetch_monthly(kind, url):
    """Return a list of 12 native-resolution float arrays, NaN off land."""
    print(f"downloading {kind}: {url}", flush=True)
    req = urllib.request.Request(url, headers={"User-Agent": "anglil.github.io/coconut"})
    with urllib.request.urlopen(req, timeout=900) as r:
        blob = r.read()
    print(f"  {len(blob)/1e6:.1f} MB", flush=True)
    import rasterio
    months = []
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        names = z.namelist()
        for m in range(1, 13):
            name = next(n for n in names if n.endswith(f"_{m:02d}.tif"))
            with rasterio.open(io.BytesIO(z.read(name))) as src:
                arr = src.read(1).astype(np.float64)
                if src.nodata is not None:
                    arr = np.where(arr == src.nodata, np.nan, arr)
            months.append(arr)
    return months


def main():
    tmax = fetch_monthly("tmax", SOURCES["tmax"])
    vapr = fetch_monthly("vapr", SOURCES["vapr"])

    total = np.zeros_like(tmax[0])
    peak = np.full_like(tmax[0], -np.inf)
    for m in range(12):
        t, e = tmax[m], vapr[m]
        es = 0.6108 * np.exp(17.27 * t / (t + 237.3))
        vpd = np.maximum(es - e, 0.0)
        total += vpd
        peak = np.fmax(peak, vpd)
    mean_vpd = total / 12.0
    peak = np.where(np.isfinite(peak), peak, np.nan)

    grids = []
    for label, native in (("mean annual VPD", mean_vpd), ("peak month VPD", peak)):
        g = fill_from_nearest_land(regrid_landmean(native))
        print(f"  {label}: min {np.nanmin(g):.2f} max {np.nanmax(g):.2f} kPa", flush=True)
        grids.append(g * 100.0)   # hundredths of kPa

    def at(g, lat, lon):
        return g[int((90 - lat) / 0.25), int((lon + 180) / 0.25)] / 100.0
    sites = [
        # want IN
        ("Funchal", 32.65, -16.91, "IN"), ("Las Palmas", 28.12, -15.43, "IN"),
        ("S/C Tenerife", 28.47, -16.25, "IN"), ("Lima", -12.05, -77.04, "IN"),
        ("Trujillo", -8.11, -79.03, "IN"), ("Piura", -5.19, -80.63, "IN"),
        ("Bermuda", 32.31, -64.78, "IN"), ("Zhanjiang", 21.27, 110.36, "IN"),
        ("Haikou", 20.04, 110.32, "IN"), ("Beihai", 21.48, 109.12, "IN"),
        ("Hong Kong", 22.32, 114.17, "IN"), ("Miami", 25.76, -80.19, "IN"),
        ("Key West", 24.56, -81.78, "IN"), ("Havana", 23.13, -82.38, "IN"),
        ("Honolulu", 21.31, -157.86, "IN"), ("Cairns", -16.92, 145.77, "IN"),
        ("Broome", -17.96, 122.24, "IN"), ("Darwin", -12.46, 130.84, "IN"),
        ("Singapore", 1.35, 103.82, "IN"), ("Colombo", 6.93, 79.86, "IN"),
        ("Rio", -22.91, -43.17, "IN"),
        # want OUT
        ("Geraldton", -28.77, 114.61, "OUT"), ("Kalbarri", -27.71, 114.16, "OUT"),
        ("Carnarvon", -24.88, 113.66, "OUT"), ("Perth", -31.95, 115.86, "OUT"),
        ("Dakhla WS", 23.71, -15.93, "OUT"), ("Laayoune", 27.15, -13.20, "OUT"),
        ("Agadir", 30.43, -9.60, "OUT"), ("Walvis Bay", -22.96, 14.51, "OUT"),
        ("Dalat", 11.94, 108.44, "OUT"), ("Baguio", 16.41, 120.59, "OUT"),
        ("Nairobi", -1.29, 36.82, "OUT"), ("Sydney", -33.87, 151.21, "OUT"),
        ("Brownsville", 25.90, -97.50, "OUT"), ("Tampa", 27.95, -82.46, "OUT"),
        ("Corpus Christi", 27.80, -97.40, "OUT"), ("Mexicali", 32.63, -115.47, "OUT"),
        ("San Diego", 32.72, -117.16, "OUT"), ("Malta", 35.90, 14.51, "OUT"),
    ]
    print("\n  site             want   meanVPD  peakVPD   (kPa)")
    for nm, la, lo, want in sites:
        print(f"  {nm:16}{want:6}{at(grids[0], la, lo):9.2f}{at(grids[1], la, lo):9.2f}")
    ins = [at(grids[1], la, lo) for _, la, lo, w in sites if w == "IN"]
    outs = [(nm, at(grids[1], la, lo)) for nm, la, lo, w in sites if w == "OUT"]
    print(f"\n  peak VPD: IN max {max(ins):.2f}; OUT sites above that: "
          f"{[n for n, v in outs if v > max(ins)] or 'none'}")

    blob = gzip.compress(encode_planes(grids), 9)
    out = os.path.join(SUNSHINE, "coconut_vpd_025_v1.b64")
    with open(out, "w") as f:
        f.write(base64.b64encode(blob).decode())
    print(f"\nwrote {out} ({os.path.getsize(out)/1e3:.0f} kB base64)")


if __name__ == "__main__":
    main()
