#!/usr/bin/env python3
"""One-shot repair of two descriptive fields in coconut_boundary_v13.

The published boundary carried metadata that contradicted its own geometry:

  rule  "S = min(L1-1.2, L2-L2floor, L3-18.0, WQn-16.2 ...)" and "WQn on a
        2.5 arc-min grid", written before the thresholds moved to 17.8 and
        16.35 and before the night minimum was refined to 30 arc-sec.
  grid  "24 per degree", taken from FINE rather than from the grid the line
        was actually contoured on. v13 was cut with --contour-sub=2, one arc-
        minute, so this sent a reader looking for a lattice that is not there.

properties.criteria was correct throughout, and the page and the drift guard
read the criteria, not the prose -- so nothing downstream was wrong. The prose
was, and a published file that misdescribes itself is worth fixing even when
nothing reads it.

The builder now derives both fields (see build_fine_coconut.py), so a rebuild
produces them correctly and this script is not needed again. It exists so the
repair of the already-published file is auditable rather than a silent hand
edit: it asserts that criteria already match the live thresholds, measures the
contour grid from the vertices instead of assuming it, and refuses to write if
a single coordinate of the geometry would change.

Run:  python3 src/repair_boundary_metadata.py [--write]
"""
import base64
import gzip
import json
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
SUN = os.path.dirname(HERE)
sys.path.insert(0, HERE)
from build_fine_coconut import THRESHOLDS  # noqa: E402

PATH = os.path.join(SUN, "coconut_boundary_v13.geojson.gz.b64")


def measure_grid(gj):
    """Recover the contouring grid from the vertices.

    Marching squares puts every vertex on a cell edge, so one coordinate lands
    exactly on the lattice and the other is interpolated. Simplification drops
    vertices without moving them, so the signature survives it.
    """
    pts = []
    for f in gj["features"]:
        g = f["geometry"]
        rings = g["coordinates"] if g["type"] == "MultiLineString" else [g["coordinates"]]
        for r in rings:
            pts.extend(r)
    a = np.asarray(pts, dtype=np.float64)
    best, share = None, 0.0
    for n in (24, 30, 60, 120, 240):
        on = lambda v: np.minimum(((v * n) + 0.5) % 1.0, 1 - (((v * n) + 0.5) % 1.0)) < 1e-7
        frac = float((on(a[:, 0] + 180) | on(90 - a[:, 1])).mean())
        if frac > share:
            best, share = n, frac
    return best, share, len(a)


def main():
    gj = json.loads(gzip.decompress(base64.b64decode(open(PATH).read())).decode())
    props = gj["properties"]

    crit = props.get("criteria") or {}
    bad = {k: (crit.get(k), v) for k, v in THRESHOLDS.items() if crit.get(k) != v}
    if bad:
        raise SystemExit(f"criteria do not match the live thresholds, so the geometry may "
                         f"not be current either -- rebuild instead of repairing: {bad}")
    print("criteria match the live thresholds")

    n, share, nv = measure_grid(gj)
    print(f"contour grid measured from {nv:,} vertices: {n} per degree "
          f"({60.0/n:g} arc-min), {100*share:.1f}% on lattice")
    if share < 0.20:
        raise SystemExit("no grid explains the vertices; not touching the file")

    before = json.dumps(gj["features"], sort_keys=True, separators=(",", ":"))
    props["grid"] = f"{n} per degree"
    props["rule"] = ("S = min(L1-1.2, L2-L2floor, L3-17.8, WQn-16.35; the last on land "
                     "only); L2floor = 15.0 - 0.10*max(0, WQn-20.0) on land, 15.0 over "
                     "water; WQn on a 30 arc-sec grid, ERA5 terms block-repeated "
                     "from 0.25 deg")
    after = json.dumps(gj["features"], sort_keys=True, separators=(",", ":"))
    assert before == after, "geometry changed; refusing to write"
    print("geometry byte-identical")

    print(f"\n  grid: {n} per degree")
    print(f"  rule: {props['rule'][:70]}...")
    if "--write" not in sys.argv:
        print("\ndry run; pass --write to apply")
        return
    blob = gzip.compress(json.dumps(gj, separators=(",", ":")).encode(), 9)
    with open(PATH, "w") as f:
        f.write(base64.b64encode(blob).decode())
    print(f"\nwrote {PATH} ({len(blob)/1e6:.2f} MB gzipped)")


if __name__ == "__main__":
    main()
