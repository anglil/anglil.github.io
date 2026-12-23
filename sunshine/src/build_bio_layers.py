#!/usr/bin/env python3
"""Add the WorldClim warmest-quarter plane the coconut criteria need.

Runs in CI, where there is network.

Why this layer. The four ERA5 temperature layers separate every known case
but one: Dalat, a tropical highland that clears the freeze minimum, the
coldest month, the annual mean and the winter warmth+light floor, yet has
summers too cool for a coconut because of its altitude. Warmest-quarter mean
(WorldClim bio10) is what sees that, and it is a temperature statistic, not
an altitude proxy.

Why a validity mask ships with it. WorldClim is a LAND dataset. The previous
version filled its ocean cells from the nearest land, which turned the open
Atlantic into blocky Voronoi patches -- constant 21.4 degC for several
degrees of longitude, then a hard step to 19.2 -- and the coconut contour
inherited those straight edges as a false southward indent west of Madeira.
Mean diurnal range (bio2) shipped here too and is gone: a large day-night
swing is mostly a dryness signature, so it was re-introducing the humidity
criterion this map deliberately excludes, and it wrongly cut La Paz,
Culiacan, inland Yucatan and Toliara, all of which grow coconuts under
irrigation.

So the fill stays, because a coastal 0.25 deg cell should take its value
from the land inside it, but the mask records where WorldClim actually had
data. The boundary builder applies the warmest-quarter criterion only where
the mask is set; over open water the ERA5 planes decide, and those are
genuinely defined there.

Outputs, same grid/format as the temperature planes (720x1440, 0.25 deg,
row 0 = 90N, col 0 = 180W), Int16:
  sunshine/coconut_bio_025_v2.b64   two planes:
    plane 0  bio10 mean temperature of warmest quarter, tenths of degC
    plane 1  1 where WorldClim had land data for that cell, else 0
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
    """10 arc-min -> 0.25 deg over valid (land) pixels only.

    Returns the regridded field with NaN where no source pixel had data, so
    the caller can keep that as the validity mask before any filling.
    """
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


def main():
    print("downloading", URL, flush=True)
    req = urllib.request.Request(URL, headers={"User-Agent": "anglil.github.io/coconut"})
    with urllib.request.urlopen(req, timeout=600) as r:
        blob = r.read()
    print(f"  {len(blob)/1e6:.1f} MB", flush=True)

    import rasterio
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        name = next(n for n in z.namelist() if n.endswith("bio_10.tif"))
        print(f"  warmest-quarter mean: {name}", flush=True)
        with rasterio.open(io.BytesIO(z.read(name))) as src:
            arr = src.read(1).astype(np.float64)
            if src.nodata is not None:
                arr = np.where(arr == src.nodata, np.nan, arr)

    coarse = regrid_landmean(arr)
    mask = (~np.isnan(coarse)).astype(np.float64)
    wq = fill_from_nearest_land(coarse)
    print(f"  regridded min {np.nanmin(wq):.1f} max {np.nanmax(wq):.1f}; "
          f"land cells {int(mask.sum()):,} of {mask.size:,} "
          f"({mask.mean()*100:.1f}%)", flush=True)

    def at(g, lat, lon):
        return g[int((90 - lat) / 0.25), int((lon + 180) / 0.25)]
    print("\n  site             warmest-qtr   onLand")
    for nm, la, lo in [("Funchal", 32.65, -16.91), ("Las Palmas", 28.12, -15.43),
                       ("Lima", -12.05, -77.04), ("Bermuda", 32.31, -64.78),
                       ("Zhanjiang", 21.27, 110.36), ("Miami", 25.76, -80.19),
                       ("Geraldton", -28.77, 114.61), ("La Paz BCS", 24.14, -110.31),
                       ("Culiacan", 24.80, -107.39), ("Merida", 20.97, -89.62),
                       ("Toliara MG", -23.35, 43.67), ("Dalat", 11.94, 108.44),
                       ("Nairobi", -1.29, 36.82),
                       ("mid-Atlantic", 33.00, -20.00)]:
        print(f"  {nm:16}{at(wq, la, lo):10.1f}{int(at(mask, la, lo)):9d}")

    blob2 = gzip.compress(encode_planes([wq * 10.0, mask]), 9)
    out = os.path.join(SUNSHINE, "coconut_bio_025_v2.b64")
    with open(out, "w") as f:
        f.write(base64.b64encode(blob2).decode())
    print(f"\nwrote {out} ({os.path.getsize(out)/1e3:.0f} kB base64)")


if __name__ == "__main__":
    main()
