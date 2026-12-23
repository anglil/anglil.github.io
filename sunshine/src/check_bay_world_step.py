#!/usr/bin/env python3
"""Why the Bay block means are off at world zooms: measure the step.

The Bay set is an NSRDB PSM v4 seven-year mean (2019-2025). Every world
layer it sat against is a single year: the CONUS domain labels itself
"NSRDB GOES CONUS native 0.06 deg patch, 2020". Drawn side by side at
zooms 3-7 that showed as a rectangle over the Bay.

This compares the two at the same points, over the original observed Bay
land pixels (flag 0) that the CONUS tiles cover. If the gap were a
definition difference it would show in every metric; a period difference
shows in the cloud-mask metrics and not in GHI, because a year's clouds
move hours between the clear and not-clear bins while the energy total
barely moves.

Both products define strict the same way -- the Bay metadata says
cloud_type == 0 (Clear) with zenith < 90, the CONUS label says
"strict=cloud_type Clear" -- so a divergence here is not definitional.

Run from anywhere:  python3 src/check_bay_world_step.py
Exit status is 0 whatever the numbers; the point is the printed report.
"""
import base64
import gzip
import json
import os

import numpy as np

SUN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TILE_DEG, RES, CELLS, PLANES = 1.8, 0.06, 30, 48
METRICS = ["strict", "clearish", "sun", "ghi"]
MDAYS = [31, 28.25, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
# Drawn lowest precedence first, so conus_fix5 wins where it has a tile and
# conus carries the rest -- notably -68_21, which fix5 lacks.
DOMAIN_DIRS = ["tiles_conus_fix5", "tiles_conus"]
RAMP = {"strict": 4200.0, "clearish": 4300.0, "sun": 4300.0, "ghi": 8.0}

_cache = {}


def tile(tx, ty):
    """Decoded tile, fix5 first then base, or None. Undoes the west delta."""
    if (tx, ty) in _cache:
        return _cache[(tx, ty)]
    out = None
    for d in DOMAIN_DIRS:
        p = os.path.join(SUN, d, f"{tx}_{ty}.b64")
        if not os.path.exists(p):
            continue
        raw = gzip.decompress(base64.b64decode(open(p).read().strip()))
        a = np.frombuffer(raw, dtype=np.uint8).reshape(PLANES, CELLS, CELLS)
        out = np.cumsum(a, axis=2, dtype=np.uint16).astype(np.uint8)
        break
    _cache[(tx, ty)] = out
    return out


def world_annual(lat, lon, mi):
    tx, ty = int(np.floor(lon/TILE_DEG)), int(np.floor(lat/TILE_DEG))
    b = tile(tx, ty)
    if b is None:
        return None
    r = int((ty*TILE_DEG + TILE_DEG - lat)/RES)
    c = int((lon - tx*TILE_DEG)/RES)
    if not (0 <= r < CELLS and 0 <= c < CELLS) or b[mi*12, r, c] == 255:
        return None
    q = b[mi*12:(mi+1)*12, r, c].astype(float)
    if mi == 3:
        return float((q*0.04*np.array(MDAYS)).sum()/365.25)
    return float((q*2).sum())


def main():
    raw = open(os.path.join(SUN, "data_fix5.json.gz.b64")).read()
    D = json.loads(gzip.decompress(base64.b64decode(raw)))
    lat = np.array(D["lat"]); lon = np.array(D["lon"]); flag = np.array(D["flag"])
    print(f"Bay set: {D['meta']['source']}")
    print(f"  years {D['meta']['years'][0]}-{D['meta']['years'][-1]}, "
          f"{len(lat):,} pixels, {int((flag == 0).sum()):,} original observed land")
    print("  world side: tiles_conus_fix5 over tiles_conus, 2020\n")
    print(f"{'metric':10s} {'n':>6} {'world-bay mean':>15} {'median':>8} "
          f"{'sd':>7} {'% of ramp':>10}")
    for mi, m in enumerate(METRICS):
        bay = np.array([D[m][i][0] for i in range(len(lat))], dtype=float)
        diff = []
        for i in np.where(flag == 0)[0]:
            w = world_annual(lat[i], lon[i], mi)
            if w is not None:
                diff.append(w - bay[i])
        d = np.array(diff)
        print(f"{m:10s} {len(d):6d} {d.mean():+15.1f} {np.median(d):+8.1f} "
              f"{d.std():7.1f} {abs(d.mean())/RAMP[m]*100:9.1f}%")
    print("\nGHI agreeing while the cloud-mask metrics do not is the signature of a")
    print("period difference rather than a definition one. There is no multi-year")
    print("reference outside the Bay to correct the world side against, and a single")
    print("year's anomaly is not spatially uniform, so the Bay falls through to the")
    print("world layers at zooms 3-7 instead. See BAY_AGG_WORLD in index.html.")


if __name__ == "__main__":
    main()
