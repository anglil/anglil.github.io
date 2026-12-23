#!/usr/bin/env python3
"""Build a 0.25 deg elevation plane for the coconut criteria.

Runs in CI, where there is network. Downloads WorldClim 2.1 elevation at
10 arc-minutes, averages it onto the same 720x1440 grid the temperature
planes use, and writes it in the same gzip+base64 varint format the page
already decodes.

Why elevation is needed. Coconut is a lowland coastal palm. Once the
annual-mean floor is lowered to admit equable maritime climates (Canaries,
Madeira, Bermuda, coastal Peru -- all of which have a coldest month above
15 degC and simply cool summers), nothing left in the temperature set
distinguishes those from equable tropical highlands. Funchal and Dalat have
the same 1-in-10-year coldest night, 11.6 degC. What separates them is
2000 m of altitude and the large diurnal range that comes with it.

Output  sunshine/coconut_elev_025_v1.b64
        one varint plane, Int16 metres, same predictor and ordering as
        coconut_temp_025_v3.b64 (row 0 = 90N, col 0 = 180W).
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
URL = "https://geodata.ucdavis.edu/climate/worldclim/2_1/base/wc2.1_10m_elev.zip"


def fetch_elev():
    print("downloading", URL, flush=True)
    req = urllib.request.Request(URL, headers={"User-Agent": "anglil.github.io/coconut"})
    with urllib.request.urlopen(req, timeout=300) as r:
        blob = r.read()
    print(f"  {len(blob)/1e6:.1f} MB", flush=True)
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        name = next(n for n in z.namelist() if n.endswith(".tif"))
        print("  reading", name, flush=True)
        data = z.read(name)
    try:
        import rasterio
        with rasterio.open(io.BytesIO(data)) as src:
            arr = src.read(1).astype(np.float64)
            nodata = src.nodata
    except ImportError:
        from PIL import Image
        Image.MAX_IMAGE_PIXELS = None
        arr = np.array(Image.open(io.BytesIO(data))).astype(np.float64)
        nodata = -32768
    if nodata is not None:
        arr = np.where(arr == nodata, np.nan, arr)
    return arr


def _halve_3to2(a, axis):
    """Exact area-weighted 3-in -> 2-out resample along one axis (ratio 1.5).

    out[2k]   = (in[3k]   + in[3k+1]/2) / 1.5
    out[2k+1] = (in[3k+1]/2 + in[3k+2]) / 1.5
    """
    a = np.moveaxis(a, axis, 0)
    n = a.shape[0]
    assert n % 3 == 0, n
    g = a.reshape(n // 3, 3, *a.shape[1:])
    lo = (g[:, 0] + g[:, 1] / 2.0) / 1.5
    hi = (g[:, 1] / 2.0 + g[:, 2]) / 1.5
    out = np.stack([lo, hi], axis=1).reshape(2 * (n // 3), *a.shape[1:])
    return np.moveaxis(out, 0, axis)


def regrid(arr):
    """10 arc-min (1080x2160) -> 0.25 deg (720x1440), area-weighted and exact.

    Both grids start at 90N / 180W and tile the globe, and the ratio is
    exactly 3:2 on each axis, so this is an aggregation rather than an
    interpolation. Ocean (nodata) counts as 0 m, matching how the
    temperature planes treat sea.
    """
    assert arr.shape == (1080, 2160), arr.shape
    a = np.nan_to_num(arr, nan=0.0)
    a = _halve_3to2(a, axis=0)
    a = _halve_3to2(a, axis=1)
    assert a.shape == (ROWS, COLS), a.shape
    return a


def encode_plane(plane):
    """Inverse of the page's decodeTempPlane: 2-D difference then zigzag varint."""
    v = np.rint(plane).astype(np.int64)
    res = v.copy()
    res[1:, :] -= v[:-1, :]
    res[:, 1:] -= v[:, :-1]
    res[1:, 1:] += v[:-1, :-1]
    flat = res.ravel()
    zz = (flat << 1) ^ (flat >> 63)
    out = bytearray()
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
    arr = fetch_elev()
    print("source grid", arr.shape, flush=True)
    grid = regrid(arr)
    print(f"regridded: min {np.nanmin(grid):.0f} m  max {np.nanmax(grid):.0f} m", flush=True)

    def at(lat, lon):
        return grid[int((90 - lat) / 0.25), int((lon + 180) / 0.25)]
    for nm, la, lo in [("Lima", -12.05, -77.04), ("Funchal", 32.65, -16.91),
                       ("Las Palmas", 28.12, -15.43), ("Bermuda", 32.31, -64.78),
                       ("Dalat", 11.94, 108.44), ("Baguio", 16.41, 120.59),
                       ("Nairobi", -1.29, 36.82), ("Miami", 25.76, -80.19)]:
        print(f"  {nm:12} {at(la, lo):7.0f} m")

    blob = gzip.compress(encode_plane(grid), 9)
    out = os.path.join(SUNSHINE, "coconut_elev_025_v1.b64")
    with open(out, "w") as f:
        f.write(base64.b64encode(blob).decode())
    print(f"wrote {out} ({os.path.getsize(out)/1e3:.0f} kB base64)")


if __name__ == "__main__":
    main()
