#!/usr/bin/env python3
"""Add WorldClim bioclim planes the coconut criteria need.

Runs in CI, where there is network.

Why. The four temperature layers cannot separate the cases. For a
conjunctive threshold rule, admitting Funchal forces L1<=11.6, L2<=15.1,
L3<=18.1, L4<=29.2; admitting Zhanjiang forces L1<=5.3, L2<=16.3, L3<=23.9,
L4<=27.2. Together that is L1<=5.3, L2<=15.1, L3<=18.1, L4<=27.2 -- and
Geraldton (10.2, 15.2, 20.0, 32.0) clears all four. Geraldton lies
numerically between Funchal and Zhanjiang on every axis, so it is admitted
necessarily, not by a bad threshold choice.

Elevation was a crude proxy for the missing axis. The real one is
oceanicity: mean diurnal range. Funchal and Zhanjiang are both equable
(small day-night swing); Geraldton, like all Mediterranean-climate coasts,
is not. The same variable subsumes what elevation was doing, because
tropical highlands have large diurnal ranges.

Outputs, same grid/format as the temperature planes (720x1440, 0.25 deg,
row 0 = 90N, col 0 = 180W), Int16:
  sunshine/coconut_bio_025_v1.b64   two planes:
    plane 0  bio2  mean diurnal range, tenths of degC
    plane 1  bio10 mean temperature of warmest quarter, tenths of degC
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
URL = "https://geodata.ucdavis.edu/climate/worldclim/2_1/base/wc2.1_10m_bio.zip"
WANT = [("bio_2", "mean diurnal range"), ("bio_10", "warmest-quarter mean")]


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
    """10 arc-min -> 0.25 deg using only valid (land) pixels in each cell.

    Filling nodata with a constant before aggregating drags every coastal
    cell toward that constant -- it put Broome's warmest quarter at 19.2 degC
    and Tenerife's at 15.8 degC, which is where all the sites of interest
    live. Aggregate numerator and count separately instead, then divide.
    """
    assert arr.shape == (1080, 2160), arr.shape
    valid = ~np.isnan(arr)
    num = _halve_3to2(_halve_3to2(np.where(valid, arr, 0.0), 0), 1)
    den = _halve_3to2(_halve_3to2(valid.astype(np.float64), 0), 1)
    return np.where(den > 1e-9, num / np.maximum(den, 1e-9), np.nan)


def fill_from_nearest_land(grid):
    """Give all-ocean cells their nearest land value, so the contour behaves
    at coastlines instead of stepping onto a sentinel."""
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


def main():
    print("downloading", URL, flush=True)
    req = urllib.request.Request(URL, headers={"User-Agent": "anglil.github.io/coconut"})
    with urllib.request.urlopen(req, timeout=600) as r:
        blob = r.read()
    print(f"  {len(blob)/1e6:.1f} MB", flush=True)

    import rasterio
    grids = []
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        names = z.namelist()
        for key, label in WANT:
            name = next(n for n in names if n.endswith(f"{key}.tif"))
            print(f"  {label}: {name}", flush=True)
            with rasterio.open(io.BytesIO(z.read(name))) as src:
                arr = src.read(1).astype(np.float64)
                if src.nodata is not None:
                    arr = np.where(arr == src.nodata, np.nan, arr)
            g = fill_from_nearest_land(regrid_landmean(arr))
            print(f"    regridded min {np.nanmin(g):.1f} max {np.nanmax(g):.1f}", flush=True)
            grids.append(g * 10.0)   # tenths of degC

    def at(g, lat, lon):
        return g[int((90 - lat) / 0.25), int((lon + 180) / 0.25)] / 10.0
    print("\n  site           diurnal  warmest-qtr")
    for nm, la, lo in [("Funchal", 32.65, -16.91), ("Las Palmas", 28.12, -15.43),
                       ("Lima", -12.05, -77.04), ("Bermuda", 32.31, -64.78),
                       ("Zhanjiang", 21.27, 110.36), ("Haikou", 20.04, 110.32),
                       ("Miami", 25.76, -80.19), ("Geraldton", -28.77, 114.61),
                       ("Kalbarri", -27.71, 114.16), ("Dakhla", 23.71, -15.93),
                       ("Dalat", 11.94, 108.44), ("Baguio", 16.41, 120.59),
                       ("Nairobi", -1.29, 36.82), ("Perth", -31.95, 115.86)]:
        print(f"  {nm:14}{at(grids[0], la, lo):8.1f}{at(grids[1], la, lo):13.1f}")

    blob2 = gzip.compress(encode_planes(grids), 9)
    out = os.path.join(SUNSHINE, "coconut_bio_025_v1.b64")
    with open(out, "w") as f:
        f.write(base64.b64encode(blob2).decode())
    print(f"\nwrote {out} ({os.path.getsize(out)/1e3:.0f} kB base64)")


if __name__ == "__main__":
    main()
