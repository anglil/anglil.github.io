#!/usr/bin/env python3
"""Build the WorldClim planes the coconut criteria need.

Runs in CI, where there is network.

Why these layers. The four ERA5 temperature planes cannot separate the
remaining cases on their own, and the plane that used to try -- L4, coldest
quarter mean plus twice sunshine hours per day -- bundles a LIGHT term that
turns out to be a yield requirement rather than a survival one. The ~2000
h/yr sunshine figure in the literature is for good cropping; a coconut
survives in far less. L4 was the only thing excluding Hualien (-7.0 margin),
Taipei (-6.1), Taitung (-3.5) and Yonaguni (-1.5), all warm and frost-free
with warmest quarters of 25.6-28.1 degC, and all of them carry coconut palms.
Their winters are cloudy, not cold.

What L4 was genuinely needed for was tropical highlands: Nairobi clears every
other floor. The variable that actually separates a highland from an equable
coast is how cold it gets AT NIGHT in the growing season, so this builds the
warmest quarter's mean daily minimum:

  warmest quarter chosen per cell as the 3 consecutive months (wrapping at
  the year end) with the highest mean tavg, then tmin averaged over them.

  IN   Funchal 17.9   La Paz 20.8   Toliara 21.3   Hualien 23.8  Yonaguni 25.9
  OUT  Dalat   15.0   Nairobi 14.9  Kunming 13.4   Bogota  8.2   Addis    9.6

That is the axis mean diurnal range was reaching for and got wrong. Diurnal
range alone is mostly a DRYNESS signature, so it cut La Paz, Culiacan, inland
Yucatan and Toliara, which are hot, dry and full of coconuts. Night minimum
combines the swing with the mean, so a hot dry place still has warm nights
while a cool highland does not.

Dropping L4 also removes a map artifact. Over the open South Atlantic L4 sits
within 0.1 degC of its own 27.0 threshold across a wide area, and its
sunshine term is noisy, so isolated single cells rose above it and smoothing
turned them into tiny closed loops -- a speckle of false exclaves off
southwestern Africa. The remaining ocean criteria are smooth.

Why a validity mask ships with these. WorldClim is a LAND dataset. Filling
its ocean cells from the nearest land turned open water into blocky Voronoi
patches -- a constant 21.4 degC for several degrees of longitude west of
Madeira, then a hard step to 19.2 -- and the coconut contour inherited those
straight edges as false southward indents. The fill stays, because a coastal
0.25 deg cell should take its value from the land inside it, but the mask
records where WorldClim actually had data; the boundary builder applies these
criteria only there, and over open water the ERA5 planes decide.

Outputs, same grid/format as the temperature planes (720x1440, 0.25 deg,
row 0 = 90N, col 0 = 180W), Int16:
  sunshine/coconut_bio_025_v3.b64   three planes:
    plane 0  warmest-quarter mean temperature, tenths of degC
    plane 1  1 where WorldClim had land data for that cell, else 0
    plane 2  warmest-quarter mean daily MINIMUM temperature, tenths of degC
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
URLS = {"tavg": BASE + "wc2.1_10m_tavg.zip", "tmin": BASE + "wc2.1_10m_tmin.zip"}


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


def fetch_monthly(kind):
    url = URLS[kind]
    print(f"downloading {kind}: {url}", flush=True)
    req = urllib.request.Request(url, headers={"User-Agent": "anglil.github.io/coconut"})
    with urllib.request.urlopen(req, timeout=900) as r:
        blob = r.read()
    print(f"  {len(blob)/1e6:.1f} MB", flush=True)
    import rasterio
    months = []
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        names = z.namelist()
        for mo in range(1, 13):
            name = next(n for n in names if n.endswith(f"_{mo:02d}.tif"))
            with rasterio.open(io.BytesIO(z.read(name))) as src:
                a = src.read(1).astype(np.float32)
                if src.nodata is not None:
                    a = np.where(a == src.nodata, np.nan, a)
            months.append(a)
    return months


def main():
    tavg = fetch_monthly("tavg")
    tmin = fetch_monthly("tmin")

    # warmest quarter per cell: 3 consecutive months, wrapping at year end
    q = np.stack([(tavg[i] + tavg[(i + 1) % 12] + tavg[(i + 2) % 12]) / 3.0
                  for i in range(12)])
    start = np.nanargmax(np.where(np.isfinite(q), q, -1e9), axis=0)
    wq_native = np.take_along_axis(q, start[None], axis=0)[0]
    tmin_stack = np.stack(tmin)
    qmin = np.stack([(tmin_stack[i] + tmin_stack[(i + 1) % 12] + tmin_stack[(i + 2) % 12]) / 3.0
                     for i in range(12)])
    wqmin_native = np.take_along_axis(qmin, start[None], axis=0)[0]
    wq_native = np.where(np.isfinite(tavg[0]), wq_native, np.nan)
    wqmin_native = np.where(np.isfinite(tavg[0]), wqmin_native, np.nan)

    coarse = regrid_landmean(wq_native.astype(np.float64))
    mask = (~np.isnan(coarse)).astype(np.float64)
    wq = fill_from_nearest_land(coarse)
    wqmin = fill_from_nearest_land(regrid_landmean(wqmin_native.astype(np.float64)))
    print(f"  warmest-quarter mean {np.nanmin(wq):.1f}..{np.nanmax(wq):.1f}; "
          f"night minimum {np.nanmin(wqmin):.1f}..{np.nanmax(wqmin):.1f}; "
          f"land cells {int(mask.sum()):,} ({mask.mean()*100:.1f}%)", flush=True)

    def at(g, lat, lon):
        return g[int((90 - lat) / 0.25), int((lon + 180) / 0.25)]
    print("\n  site             warmQtr  nightMin   onLand")
    for nm, la, lo in [("Funchal", 32.65, -16.91), ("Lima", -12.05, -77.04),
                       ("Bermuda", 32.31, -64.78), ("Zhanjiang", 21.27, 110.36),
                       ("La Paz BCS", 24.14, -110.31), ("Culiacan", 24.80, -107.39),
                       ("Toliara MG", -23.35, 43.67), ("Yonaguni JP", 24.45, 123.00),
                       ("Hualien TW", 23.98, 121.60), ("Taitung TW", 22.76, 121.14),
                       ("Ishigaki JP", 24.34, 124.16), ("Dalat", 11.94, 108.44),
                       ("Nairobi", -1.29, 36.82), ("Kunming", 25.04, 102.71),
                       ("Bogota", 4.71, -74.07), ("mid-Atlantic", 33.00, -20.00)]:
        print(f"  {nm:16}{at(wq, la, lo):8.1f}{at(wqmin, la, lo):10.1f}{int(at(mask, la, lo)):8d}")

    blob2 = gzip.compress(encode_planes([wq * 10.0, mask, wqmin * 10.0]), 9)
    out = os.path.join(SUNSHINE, "coconut_bio_025_v3.b64")
    with open(out, "w") as f:
        f.write(base64.b64encode(blob2).decode())
    print(f"\nwrote {out} ({os.path.getsize(out)/1e3:.0f} kB base64)")


if __name__ == "__main__":
    main()
