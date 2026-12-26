#!/usr/bin/env python3
"""Screen third-party occurrence records against the published coconut boundary.

check_sites.py is entirely internal: the 91 locations that set the thresholds
are the same 91 the score is read back from. This script asks the other
question -- whether occurrence records collected by other people, for other
reasons, fall inside the line the map draws.

The data are not committed here. They are a GBIF download, citable by DOI and
re-fetchable from it:

    GBIF.org (07 August 2015) GBIF Occurrence Download
    https://doi.org/10.15468/dl.ycd8jz
    Cocos nucifera L., records carrying coordinates, no geospatial issue.

Pass the occurrence.txt out of that archive as the first argument.

The test runs one way only, and saying so matters more than the number it
prints. A record inside the envelope is weak confirmation, because the archive
holds planted and maintained palms while the rule is about unassisted
survival; the 2015 snapshot populates establishmentMeans for none of its
records, so the two cannot be separated within it. A record outside the
envelope is a candidate false negative, worth no more than the record itself
attests -- a herbarium sheet says a palm was collected, not that it persisted
unaided. And presence-only data cannot bound any threshold from below, so
nothing here speaks to the asymmetry check_sites reports for L3 and the gate.

Reporting the bare fraction outside the line would mislead, because three
unrelated things produce it. Each distinct coordinate is assigned to the first
category it fits:

  inside    inside the drawn polygon.
  nonland   outside, on a cell the 0.25 deg land mask calls water: small
            islands and sand spits, Wallis, Futuna, Isla Mujeres. The criteria
            drawn from WorldClim do not apply there at all.
  artefact  outside, on land, but the conjunction passes. The line is
            contoured where half of a 0.25 deg cell's LAND passes, so a narrow
            coast or valley floor can fall outside a line its climate clears.
  rejected  outside, on land, and the conjunction rejects it. Only these bear
            on whether the thresholds are too strict.

The verdict is point-in-polygon against the published boundary, the same test
score_drawn_line() applies in check_sites.py, because the polygon is what the
map claims. The 0.25 deg margin field is reported beside it to name the
criterion nearest to binding, but is deliberately not the verdict: at 0.25 deg
the rule scores 84/91, missing Cali, Medellin and Brasilia on cell resolution
alone, so reading the verdict off it would invent "outside" results in exactly
the valley settings where occurrence records collect.

The crossing test below is vectorised, where check_sites walks one point at a
time. Two implementations of one predicate drift apart silently, so --selftest
scores the 91 reference sites through this code and fails loudly unless it
reproduces the 91/91 that script reports for the drawn line.

Run:  python3 src/screen_occurrences.py path/to/occurrence.txt
      python3 src/screen_occurrences.py --selftest
"""
import base64
import csv
import gzip
import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from build_coconut_boundary import (  # noqa: E402
    THRESHOLDS, l2_floor, load_planes, load_scaled,
)

SUN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CRITERIA = ["L1 freeze", "L2 coldest mo", "L3 annual mean", "WQn night min"]


def load_boundary():
    path = os.path.join(SUN, "coconut_boundary_v13.geojson.gz.b64")
    gj = json.loads(gzip.decompress(base64.b64decode(open(path).read())).decode())
    byname = {f["properties"].get("name"): f for f in gj["features"]}

    def rings(f):
        g = f["geometry"]
        return g["coordinates"] if g["type"] == "MultiLineString" else [g["coordinates"]]

    outer = rings(byname["boundary_S0"])
    pock = rings(byname["boundary_S0_pockets"]) if "boundary_S0_pockets" in byname else []
    return outer, pock


def inside_rings(lon, lat, ringset):
    """Even-odd crossing count, vectorised. Mirrors check_sites.crosses()."""
    acc = np.zeros(len(lon), dtype=np.int64)
    for ring in ringset:
        a = np.asarray(ring, dtype=np.float64)
        if len(a) < 3:
            continue
        x1, y1 = a[:, 0], a[:, 1]
        x2, y2 = np.roll(x1, -1), np.roll(y1, -1)
        if lat.min() > max(y1.max(), y2.max()) or lat.max() < min(y1.min(), y2.min()):
            continue
        dy = np.where(y2 - y1 == 0.0, 1e-18, y2 - y1)
        straddle = (y1[None, :] > lat[:, None]) != (y2[None, :] > lat[:, None])
        xint = (x2 - x1)[None, :] * (lat[:, None] - y1[None, :]) / dy[None, :] + x1[None, :]
        acc += (straddle & (lon[:, None] < xint)).sum(axis=1)
    return acc % 2 == 1


def inside_boundary(lon, lat):
    outer, pock = load_boundary()
    ins = inside_rings(lon, lat, outer)
    if pock:
        ins &= ~inside_rings(lon, lat, pock)
    return ins


def margins(lat, lon):
    """Per-criterion margin at 0.25 deg, plus the cell's land flag."""
    planes = load_planes(os.path.join(SUN, "coconut_temp_025_v3.b64"), 4)
    bio = load_scaled(os.path.join(SUN, "coconut_bio_025_v3.b64"), 3, 1.0)
    bio = np.stack([bio[0] / 10.0, bio[1], bio[2] / 10.0])
    l1, l2, l3, _ = planes
    _, onland, wqn = bio
    r = np.clip(((90.0 - lat) / 0.25 - 0.5).round().astype(int), 0, l1.shape[0] - 1)
    c = np.clip(((lon + 180.0) / 0.25 - 0.5).round().astype(int), 0, l1.shape[1] - 1)
    land = onland[r, c] > 0.5
    M = np.stack([
        l1[r, c] - THRESHOLDS["L1"],
        l2[r, c] - l2_floor(wqn[r, c], land),
        l3[r, c] - THRESHOLDS["L3"],
        np.where(land, wqn[r, c] - THRESHOLDS["WQN"], 99.0),
    ])
    return M, land


def selftest():
    """Reproduce check_sites' drawn-line score through this module's predicate."""
    from check_sites import COCONUT, NON_COCONUT
    sites = [(n, la, lo, True) for n, la, lo in COCONUT] + \
            [(n, la, lo, False) for n, la, lo in NON_COCONUT]
    lat = np.array([s[1] for s in sites])
    lon = np.array([s[2] for s in sites])
    ins = inside_boundary(lon, lat)
    wrong = [(sites[i][0], sites[i][3], bool(ins[i]))
             for i in range(len(sites)) if bool(ins[i]) != sites[i][3]]
    print(f"drawn-line score through this module: "
          f"{len(sites) - len(wrong)}/{len(sites)}")
    for n, want, got in wrong:
        print(f"  {n:16s} should be {'in ' if want else 'out'}, got "
              f"{'in' if got else 'out'}")
    if wrong:
        print("\nFAIL: this disagrees with check_sites.score_drawn_line, which "
              "reports 91/91. The two crossing tests have drifted apart; fix "
              "before trusting any screen below.")
        return 1
    print("OK: agrees with check_sites.score_drawn_line")
    return 0


def read_occurrences(path):
    with open(path, newline="", encoding="utf-8", errors="replace") as f:
        rd = csv.reader(f, delimiter="\t", quoting=csv.QUOTE_NONE)
        hdr = next(rd)
        rows = [row for row in rd if len(row) == len(hdr)]
    col = {k: hdr.index(k) for k in hdr}

    def g(row, k):
        return row[col[k]].strip() if k in col else ""

    seen, recs = set(), []
    for row in rows:
        try:
            la, lo = float(g(row, "decimalLatitude")), float(g(row, "decimalLongitude"))
        except ValueError:
            continue
        if not (-90.0 <= la <= 90.0 and -180.0 <= lo <= 180.0):
            continue
        key = (round(la, 3), round(lo, 3))
        if key in seen:
            continue
        seen.add(key)
        recs.append((la, lo, g(row, "countryCode"), g(row, "basisOfRecord"),
                     g(row, "year"), g(row, "establishmentMeans")))
    return len(rows), recs


def main():
    if "--selftest" in sys.argv[1:]:
        raise SystemExit(selftest())
    if len(sys.argv) < 2:
        raise SystemExit(__doc__.strip().splitlines()[-2].strip())

    nrows, recs = read_occurrences(sys.argv[1])
    lat = np.array([x[0] for x in recs])
    lon = np.array([x[1] for x in recs])
    n = len(recs)
    em = sum(1 for x in recs if x[5])
    print(f"records {nrows}   distinct coordinates {n}   "
          f"carrying establishmentMeans {em}\n")

    ins = inside_boundary(lon, lat)
    M, land = margins(lat, lon)
    S = M.min(axis=0)

    cat = np.full(n, 3)                       # rejected
    cat[~ins & land & (S >= 0.0)] = 2         # artefact
    cat[~ins & ~land] = 1                     # nonland
    cat[ins] = 0                              # inside
    lab = ["inside the drawn polygon",
           "outside: cell not land at 0.25 deg",
           "outside: rule passes, polygon excludes",
           "outside: rule rejects"]
    for c, name in enumerate(lab):
        k = int((cat == c).sum())
        print(f"  {name:<42}{k:5}  ({100.0 * k / n:5.1f}%)")

    res = int(((cat == 1) | (cat == 2)).sum())
    print(f"\n  excluded by resolution rather than climate: {res}/{n} "
          f"({100.0 * res / n:.1f}%)")

    print(f"\n--- rule rejects, in full ({int((cat == 3).sum())}) ---")
    print(f"{'ctry':>5} {'basis':<19}{'year':>6}  {'lat':>8}{'lon':>9}  "
          f"{'binding':<15}{'margin':>7}")
    for i in sorted(np.where(cat == 3)[0], key=lambda j: -S[j]):
        la, lo, cc, bo, yr, _ = recs[i]
        k = int(M[:, i].argmin())
        print(f"{cc:>5} {bo[:18]:<19}{yr:>6}  {la:8.3f}{lo:9.3f}  "
              f"{CRITERIA[k]:<15}{M[k, i]:+7.2f}")


if __name__ == "__main__":
    main()
