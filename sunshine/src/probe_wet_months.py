#!/usr/bin/env python3
"""Diagnostic only: can a monthly cool-and-wet count replace the quarter gate?

The coldest-quarter gate removes northern Taiwan but not Baguio, whose
problem is the other season: at 1,500 m its growing season is the monsoon,
so the crown sits wet at night temperatures a coconut barely tolerates. A
quarter fixed to the coldest three months cannot see that.

A monthly index can see both. For thresholds (T, P), count the months with
mean daily minimum below T and precipitation above P; gate the cell when
that count reaches N. Northern Taiwan should qualify on its winter
drizzle, Baguio on its summer monsoon, and no coconut site on either.

Writes and commits nothing. Prints the threshold combinations that work,
so a plateau can be told from a fitted point.
"""
import io
import os
import sys
import urllib.request
import zipfile

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from check_sites import COCONUT, NON_COCONUT

BASE = "https://geodata.ucdavis.edu/climate/worldclim/2_1/base/"
H, W, FINE = 4320, 8640, 24
MUST_GO = ["Taipei", "Keelung", "Yilan", "Baguio"]


def fetch(kind):
    print(f"  downloading {kind}", flush=True)
    req = urllib.request.Request(f"{BASE}wc2.1_2.5m_{kind}.zip",
                                 headers={"User-Agent": "anglil.github.io/coconut"})
    with urllib.request.urlopen(req, timeout=1800) as r:
        blob = r.read()
    import rasterio
    out = np.empty((12, H, W), dtype=np.float32)
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        names = z.namelist()
        for mo in range(12):
            nm = next(n for n in names if n.endswith(f"_{mo+1:02d}.tif"))
            with rasterio.open(io.BytesIO(z.read(nm))) as src:
                a = src.read(1).astype(np.float32)
                nod = src.nodata
            out[mo] = np.where(a == nod, np.nan, a) if nod is not None else a
    return out


def main():
    tmin = fetch("tmin")
    prec = fetch("prec")
    sites = [(n, la, lo, True) for n, la, lo in COCONUT] + \
            [(n, la, lo, False) for n, la, lo in NON_COCONUT]
    series = {}
    for n, la, lo, want in sites:
        r = int((90.0-la)*FINE); c = int((lo+180.0)*FINE)
        t = tmin[:, r, c]; p = prec[:, r, c]
        if not (np.isfinite(t).all() and np.isfinite(p).all()):
            continue                      # no WorldClim here; judged on 3 criteria
        series[n] = (t, p, want)
    print(f"\n{len(series)} sites with WorldClim monthly data "
          f"({sum(1 for v in series.values() if v[2])} coconut)")
    missing = [n for n, _, _, _ in sites if n not in series]
    print(f"no data, so never gated: {missing}")

    print("\nmonths below T with more than P mm, at the sites that decide:")
    print(f"  {'site':14s} " + " ".join(f"T{t:.0f}/P{p}" for t, p in
                                        ((17, 150), (17, 200), (18, 200), (18, 250))))
    for n in MUST_GO + ["Brasilia", "Medellin", "Cali", "Hualien", "Shantou",
                        "Mumbai", "Kochi", "Manila", "Singapore", "Funchal"]:
        if n not in series:
            continue
        t, p, _ = series[n]
        cnt = [int(((t < T) & (p > P)).sum()) for T, P in
               ((17, 150), (17, 200), (18, 200), (18, 250))]
        print(f"  {n:14s} " + "    ".join(f"{c:2d}" for c in cnt))

    good = []
    for T in np.arange(15.5, 20.01, 0.25):
        for P in range(80, 401, 10):
            for N in (1, 2, 3):
                gated = {n for n, (t, p, _) in series.items()
                         if int(((t < T) & (p > P)).sum()) >= N}
                if not all(m in gated for m in MUST_GO if m in series):
                    continue
                wrong = [n for n in gated if series[n][2]]
                if not wrong:
                    good.append((round(float(T), 2), P, N))
    print(f"\ncombinations gating all of {MUST_GO} and no coconut site: {len(good)}")
    if good:
        for N in (1, 2, 3):
            g = [(T, P) for T, P, n in good if n == N]
            if g:
                print(f"  N>={N}: {len(g)} pairs, "
                      f"T {min(t for t, _ in g)}-{max(t for t, _ in g)}, "
                      f"P {min(p for _, p in g)}-{max(p for _, p in g)}")
        mid = good[len(good)//2]
        T, P, N = mid
        gated = {n for n, (t, p, _) in series.items()
                 if int(((t < T) & (p > P)).sum()) >= N}
        print(f"\n  midpoint T={T} P={P} N>={N} gates: {sorted(gated)}")


if __name__ == "__main__":
    main()
