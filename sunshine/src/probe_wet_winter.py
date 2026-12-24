#!/usr/bin/env python3
"""Diagnostic only: does a cool-season wetness axis separate northern Taiwan?

Nothing is written or committed. This answers one question before any layer
is built: is there a variable on which Taipei, Keelung and Yilan sit on the
far side of Hualien, Taitung, Shantou and Yonaguni?

Why it might exist. Coconut bud rot (Phytophthora) needs the crown to stay
wet at cool temperatures; the north-east monsoon buries northern Taiwan in
winter drizzle while Hualien and Taitung sit in its lee. That is the
"cool and wet" mechanism, and it is not soil water -- irrigation is assumed
everywhere on this map and is not in question here.

Why it is not obvious. Winter sunshine, the first candidate, fails on its
own test: Hualien is the cloudiest of the group at 1.6 h/day against
Taipei's 2.4. Cloud and rain are not the same thing on that coast --
Hualien's cloud is orographic, its rain is summer typhoons -- so
precipitation and humidity may still separate where sunshine does not.

Candidates reported, all over the coldest quarter:
  prec    mean monthly precipitation, mm
  vapr    mean vapour pressure, kPa
  vpd     mean daytime deficit, es(tmax) - vapr, kPa
  tavg    mean temperature, for context

A usable axis must put every OUT site on one side of every IN site. The
printed gap says whether one does.
"""
import io
import os
import sys
import urllib.request
import zipfile

import numpy as np

BASE = "https://geodata.ucdavis.edu/climate/worldclim/2_1/base/"
RES = "2.5m"
H, W = 4320, 8640
FINE = 24

# (name, lat, lon, must be excluded?)
SITES = [
    ("Taipei", 25.03, 121.57, True), ("Keelung", 25.13, 121.74, True),
    ("Yilan", 24.757, 121.753, True),
    ("Hualien", 23.98, 121.60, False), ("Taitung", 22.76, 121.14, False),
    ("Shantou", 23.35, 116.68, False), ("Yonaguni", 24.45, 123.00, False),
    ("Hong Kong", 22.32, 114.17, False), ("Haikou", 20.04, 110.32, False),
    ("Funchal", 32.65, -16.91, False), ("Tenerife", 28.4682, -16.2546, False),
    ("Medellin", 6.24, -75.58, False), ("Cali", 3.44, -76.52, False),
    ("Lima", -12.05, -77.04, False), ("Brasilia", -15.79, -47.88, False),
    ("Durban", -29.86, 31.02, False), ("Bermuda", 32.31, -64.78, False),
    # excluded elsewhere, included here to show the axis does not break them
    ("Xiamen", 24.48, 118.09, True), ("Baguio", 16.41, 120.59, True),
    ("Swakopmund", -22.68, 14.53, True), ("Nairobi", -1.29, 36.82, True),
]


def fetch(kind):
    url = f"{BASE}wc2.1_{RES}_{kind}.zip"
    print(f"  downloading {kind}", flush=True)
    req = urllib.request.Request(url, headers={"User-Agent": "anglil.github.io/coconut"})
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
            if nod is not None:
                a = np.where(a == nod, np.nan, a)
            out[mo] = a
    print(f"    {kind} read", flush=True)
    return out


def main():
    tavg = fetch("tavg")
    rc = {n: (int((90.0-la)*FINE), int((lo+180.0)*FINE)) for n, la, lo, _ in SITES}
    # coldest quarter per site, from tavg
    cold = {}
    for n, (r, c) in rc.items():
        m = tavg[:, r, c]
        if not np.isfinite(m).all():
            cold[n] = None
            continue
        q = [(float(np.mean([m[i], m[(i+1) % 12], m[(i+2) % 12]])), i) for i in range(12)]
        cold[n] = min(q)[1]
    tmax = fetch("tmax")
    vapr = fetch("vapr")
    prec = fetch("prec")

    def qmean(arr, n):
        r, c = rc[n]; i = cold[n]
        if i is None:
            return float("nan")
        return float(np.mean([arr[(i+k) % 12, r, c] for k in range(3)]))

    rows = []
    for n, la, lo, out in SITES:
        if cold[n] is None:
            print(f"  {n}: no data"); continue
        es = lambda t: 0.6108*np.exp(17.27*t/(t+237.3))
        r, c = rc[n]; i = cold[n]
        vpd = float(np.mean([max(float(es(tmax[(i+k) % 12, r, c]) - vapr[(i+k) % 12, r, c]), 0.0)
                             for k in range(3)]))
        rows.append((n, out, qmean(prec, n), qmean(vapr, n), vpd, qmean(tavg, n)))

    print(f"\n{'site':12s} {'want':>5} {'prec mm':>9} {'vapr kPa':>9} "
          f"{'vpd kPa':>8} {'tavg':>6}")
    for n, out, p, v, d, t in rows:
        print(f"{n:12s} {'OUT' if out else 'in':>5} {p:9.0f} {v:9.2f} {d:8.2f} {t:6.1f}")

    tw = [n for n, *_ in rows if n in ("Taipei", "Keelung", "Yilan")]
    keep = [n for n, *_ in rows if n in ("Hualien", "Taitung", "Shantou", "Yonaguni")]
    print(f"\nseparation on the Taiwan question "
          f"({'/'.join(tw)} must leave, {'/'.join(keep)} must stay):")
    for k, lab in ((2, "prec"), (3, "vapr"), (4, "vpd")):
        a = [r[k] for r in rows if r[0] in tw]
        b = [r[k] for r in rows if r[0] in keep]
        gap_hi = min(a) - max(b)      # OUT group entirely above IN group
        gap_lo = min(b) - max(a)      # OUT group entirely below IN group
        best = max(gap_hi, gap_lo)
        how = "OUT above IN" if gap_hi > gap_lo else "OUT below IN"
        print(f"  {lab:5s} OUT {min(a):8.2f}..{max(a):8.2f}   "
              f"IN {min(b):8.2f}..{max(b):8.2f}   "
              f"{'SEPARATES' if best > 0 else 'overlaps '} ({how}, gap {best:+.2f})")


if __name__ == "__main__":
    main()
