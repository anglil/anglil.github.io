#!/usr/bin/env python3
"""How much of the coastal warmth in the freeze-minimum plane is sea surface?

A 0.25 deg shoreline cell is part water, so its reanalysis temperature is
partly sea surface, and on a radiative freeze night the sea is much the
warmer of the two. That matters for the coconut line, which on cold-winter
coasts runs a little seaward of the true land limit.

This script measures it. For every mixed coastal cell in a box it compares
the actual freeze minimum against a linear blend of that cell's nearest
pure-land and pure-sea neighbours in the same row, weighted by a water
fraction rasterised from the shipped 10 m coastline. Two readings:

  - against that blend, versus against the pure-land neighbour alone. If
    mixing drives the warmth, the blend fits far better.
  - by water-fraction band. Pure mixing would track the prediction at every
    band; saturation means real maritime moderation is in there too.

It also reports what a water-fraction screen would cost, which is why the
line keeps these cells: the same property is what lets small islands
register at all.

Run from anywhere:  python3 src/check_coastal_mixing.py
Exit status is 0 whatever the numbers; the point is the printed report.
"""
import base64
import gzip
import os
import sys

import numpy as np
from scipy import ndimage

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from build_coconut_boundary import load_planes, load_scaled, margin_field

SUN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SUB = 20          # 0.0125 deg subcells per 0.25 deg cell, for the regional fills
SUB_GLOBAL = 5    # coarser for the one global pass, which is 20x the area

# Cold-winter coasts where the question bites. seed must be open water.
COASTS = [
    ("Gulf / NE Mexico",      20.0,  31.0, -101.0, -92.0,  25.0,  -95.0),
    ("S Brazil / Uruguay",   -35.0, -25.0,  -56.0, -46.0, -31.0,  -48.0),
    ("SE China / Taiwan str",  20.0,  28.0,  115.0, 123.0,  23.0,  119.5),
    ("SE Australia",         -39.0, -28.0,  147.0, 156.0, -33.0,  154.0),
]


def load_coastline():
    """Decode coastline10.b64.part0-1 the way index.html's loadCoast does."""
    b64 = "".join(open(os.path.join(SUN, f"coastline10.b64.part{i}")).read()
                  for i in (0, 1))
    buf = np.frombuffer(gzip.decompress(base64.b64decode(b64)), dtype=np.uint8)
    pos = 0

    def uvar():
        nonlocal pos
        v = 0
        s = 0
        while True:
            b = int(buf[pos]); pos += 1
            v |= (b & 0x7F) << s
            if not (b & 0x80):
                return v
            s += 7

    def svar():
        v = uvar()
        return (v >> 1) ^ (-(v & 1))

    lines = []
    for _ in range(uvar()):
        n = uvar()
        x = svar(); y = svar()
        xs = [x]; ys = [y]
        for _ in range(n - 1):
            x += svar(); y += svar()
            xs.append(x); ys.append(y)
        lines.append((np.array(xs) / 100000.0, np.array(ys) / 100000.0))
    return lines


def water_fraction(lines, lat0, lat1, lon0, lon1, seed_lat, seed_lon, pad=1.0, sub=SUB):
    """Rasterise the coastline as barriers, flood-fill from open ocean.

    Point-in-polygon does not work on this layer: only islands are closed
    rings, continents arrive as open lines.
    """
    a0, a1, o0, o1 = lat0 - pad, lat1 + pad, lon0 - pad, lon1 + pad
    res = 0.25 / sub
    H = int(round((a1 - a0) / res)); W = int(round((o1 - o0) / res))
    bar = np.zeros((H, W), dtype=bool)
    for xs, ys in lines:
        if xs.max() < o0 or xs.min() > o1 or ys.max() < a0 or ys.min() > a1:
            continue
        dx = np.diff(xs); dy = np.diff(ys)
        n = np.maximum(1, (np.hypot(dx, dy) / (res * 0.5)).astype(int))
        for i in range(len(dx)):
            t = np.linspace(0, 1, n[i] + 1)
            r = ((a1 - (ys[i] + dy[i] * t)) / res).astype(int)
            c = (((xs[i] + dx[i] * t) - o0) / res).astype(int)
            ok = (r >= 0) & (r < H) & (c >= 0) & (c < W)
            bar[r[ok], c[ok]] = True
    lab, _ = ndimage.label(~bar)
    s = lab[int((a1 - seed_lat) / res), int((seed_lon - o0) / res)]
    if s == 0:
        raise SystemExit("seed landed on a coastline pixel; move it")
    water = lab == s
    r0 = int(round((a1 - lat1) / res)); c0 = int(round((lon0 - o0) / res))
    nr = int(round((lat1 - lat0) / 0.25)); nc = int(round((lon1 - lon0) / 0.25))
    w = water[r0:r0 + nr * sub, c0:c0 + nc * sub]
    w = w.reshape(nr, sub, nc, sub).mean(axis=(1, 3))
    r_top = int(round((90 - lat1) / 0.25))
    c_left = int(round((lon0 + 180) / 0.25))
    return np.arange(r_top, r_top + nr), np.arange(c_left, c_left + nc), w


def main():
    lines = load_coastline()
    planes = load_planes(os.path.join(SUN, "coconut_temp_025_v3.b64"), 4)
    L1 = planes[0]

    print("freeze minimum at mixed coastal cells: linear mixing or real coast?\n")
    for name, a0, a1, o0, o1, sa, so in COASTS:
        rows, cols, W = water_fraction(lines, a0, a1, o0, o1, sa, so)
        box = L1[rows[0]:rows[-1] + 1, cols[0]:cols[-1] + 1]
        pred, act, lnd, ws = [], [], [], []
        for i in range(W.shape[0]):
            rw, rl = W[i], box[i]
            lc = np.where(rw < 0.02)[0]; sc = np.where(rw > 0.98)[0]
            if not len(lc) or not len(sc):
                continue
            for j in np.where((rw >= 0.02) & (rw <= 0.98))[0]:
                lj = lc[np.argmin(abs(lc - j))]; sj = sc[np.argmin(abs(sc - j))]
                pred.append((1 - rw[j]) * rl[lj] + rw[j] * rl[sj])
                act.append(rl[j]); lnd.append(rl[lj]); ws.append(rw[j])
        p, a, l, w = map(np.array, (pred, act, lnd, ws))
        if len(a) < 10:
            print(f"{name}: too few mixed cells"); continue
        r2b = np.corrcoef(p, a)[0, 1] ** 2
        r2l = np.corrcoef(l, a)[0, 1] ** 2
        print(f"{name}  ({len(a)} mixed coastal cells)")
        print(f"  vs linear blend : r2={r2b:.2f}  "
              f"RMS={np.sqrt(np.mean((a - p) ** 2)):.2f} C")
        print(f"  vs pure land    : r2={r2l:.2f}  "
              f"RMS={np.sqrt(np.mean((a - l) ** 2)):.2f} C")
        for lo, hi in ((0.02, 0.25), (0.25, 0.5), (0.5, 0.75), (0.75, 0.98)):
            m = (w >= lo) & (w < hi)
            if m.sum() >= 3:
                print(f"    w {lo:.2f}-{hi:.2f} n={m.sum():3d}  "
                      f"actual {np.mean(a[m] - l[m]):+5.2f} C over land, "
                      f"mixing predicts {np.mean(p[m] - l[m]):+5.2f}")
        print()

    # What a water-fraction screen would cost. Needs global coverage, so the
    # fill runs once over the whole grid at the same subcell size.
    print("cost of screening water-dominated cells out of the line:")
    res = 0.25 / SUB_GLOBAL
    H, W = int(180 / res), int(360 / res)
    bar = np.zeros((H, W), dtype=bool)
    for xs, ys in lines:
        dx = np.diff(xs); dy = np.diff(ys)
        n = np.maximum(1, (np.hypot(dx, dy) / (res * 0.5)).astype(int))
        for i in range(len(dx)):
            t = np.linspace(0, 1, n[i] + 1)
            r = ((90 - (ys[i] + dy[i] * t)) / res).astype(int)
            c = (((xs[i] + dx[i] * t) + 180) / res).astype(int)
            ok = (r >= 0) & (r < H) & (c >= 0) & (c < W)
            bar[r[ok], c[ok]] = True
    lab, _ = ndimage.label(~bar)
    water = lab == lab[int((90 + 30) / res), int((-140 + 180) / res)]
    for la in range(-80, 81, 2):          # the fill cannot cross the seam
        r = int((90 - la) / res)
        x, y = lab[r, 0], lab[r, W - 1]
        if x and y and x != y and (water[r, 0] or water[r, W - 1]):
            water |= (lab == x) | (lab == y)
    wg = water.reshape(720, SUB_GLOBAL, 1440, SUB_GLOBAL).mean(axis=(1, 3))

    bio = load_scaled(os.path.join(SUN, "coconut_bio_025_v3.b64"), 3, 1.0)
    bio = np.stack([bio[0] / 10.0, bio[1], bio[2] / 10.0])
    viable = (margin_field(planes, bio) >= 0) & (bio[1] > 0.5)
    print(f"  viable land cells {viable.sum():,}; "
          f"{int((viable & (wg > 0.5)).sum()):,} "
          f"({(viable & (wg > 0.5)).sum() / viable.sum() * 100:.1f}%) are over half water")

    from check_sites import COCONUT, NON_COCONUT
    def at(la, lo):
        return wg[int(round((90 - la) / 0.25 - 0.5)),
                  int(round((lo + 180) / 0.25 - 0.5))]
    co = sorted(((n, at(la, lo)) for n, la, lo in COCONUT), key=lambda r: -r[1])
    nc = [(n, at(la, lo)) for n, la, lo in NON_COCONUT]
    print(f"  coconut sites over half water: "
          f"{sum(1 for _, v in co if v > 0.5)} of {len(co)}"
          f"   non-coconut: {sum(1 for _, v in nc if v > 0.5)} of {len(nc)}")
    print("  highest: " + ", ".join(f"{n} {v:.2f}" for n, v in co[:5]))


if __name__ == "__main__":
    main()
