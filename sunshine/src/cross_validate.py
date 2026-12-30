#!/usr/bin/env python3
"""Leave-one-out and spatially blocked cross-validation of the coconut rule.

Every threshold on the page was fitted to the whole check list in
check_sites.py, so its 91/91 is a training score. This refits the four scalar
thresholds on a subset and classifies the sites withheld from it.

Refit rule (deterministic, in place of the hand-run sequence of adjustments
that produced the published values). For each threshold:

  upper bound = the smallest value of that criterion among presence sites
                in the training set (a lower threshold keeps them all);
  lower bound = the largest value among absence sites in the training set
                that this criterion ALONE rejects under the published
                parameters (a higher threshold keeps rejecting them);
  threshold   = the midpoint of the two, or the published value when the
                training set leaves no lower bound.

The coldest-month criterion is refitted on its base: a site's value is its
coldest month plus the relief it earns, 0.10 per degree of night minimum above
20 C, so the sliding floor keeps its published shape. The pivot, the slope and
the cool-wet gate are held fixed, as is the structure of the rule: with one
dataset that structure cannot itself be validated.

Two tests. Leave-one-out withholds each site in turn. Spatial blocking
withholds clusters whole, because the list holds near-duplicates (Florianopolis
and Laguna, Walvis Bay and Swakopmund, the three northern Taiwan sites): sites
are joined by single linkage at 200 km and each resulting block is withheld at
once.

Site values are what the build scored: the three ERA5 criteria from the shipped
0.25 deg planes at the site's cell, the night minimum at 30 arc-sec from
coconut_fine_sites.json, and the gate's verdict from the shipped 2.5 arc-min
bitmask. Run from anywhere:  python3 src/cross_validate.py
"""
import base64
import gzip
import json
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SUN = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import numpy as np

from build_coconut_boundary import load_planes
from check_sites import COCONUT, NON_COCONUT

PUB = {"L1": 1.2, "L2": 15.0, "L3": 17.8, "WQN": 16.35}
WQ0, WREL = 20.0, 0.10
LINK_KM = 200.0


def gate_bits():
    raw = gzip.decompress(base64.b64decode(open(os.path.join(
        SUN, "coconut_gate_fine_v1.b64")).read()))
    return np.unpackbits(np.frombuffer(raw, dtype=np.uint8))[:4320*8640].reshape(4320, 8640)


def site_table():
    l1, l2, l3, _ = load_planes(os.path.join(SUN, "coconut_temp_025_v3.b64"), 4)
    fine = json.load(open(os.path.join(SUN, "coconut_fine_sites.json")))["sites"]
    gate = gate_bits()
    rows = []
    for want, group in ((True, COCONUT), (False, NON_COCONUT)):
        for name, la, lo in group:
            r, c = int((90.0-la)/0.25), int((lo+180.0)/0.25)
            rec = fine[name]
            # A site the build snapped to a land cell that only the coastline
            # mask knows was judged without WorldClim: no night minimum, no
            # relief on the coldest-month floor and no gate. Its reported
            # wqn30 is read inland (wqn30_from_km) and is not what decided it.
            coast_only = rec.get("wqn30") is None or "wqn30_from_km" in rec
            w = None if coast_only else rec["wqn30"]
            gated = (not coast_only) and \
                bool(gate[int((90.0-la)*24), int((lo+180.0)*24)])
            rows.append({"name": name, "lat": la, "lon": lo, "present": want,
                         "L1": float(l1[r, c]),
                         # coldest month plus its relief: compared to the base
                         "L2": float(l2[r, c]) + (WREL*max(0.0, w-WQ0) if w is not None else 0.0),
                         "L3": float(l3[r, c]),
                         "WQN": w,            # None where WorldClim has no land
                         "gated": gated})
    return rows


def failing(row, thr):
    out = [k for k in ("L1", "L2", "L3") if row[k] < thr[k]]
    if row["WQN"] is not None and row["WQN"] < thr["WQN"]:
        out.append("WQN")
    return out


def viable(row, thr):
    return not failing(row, thr) and not row["gated"]


def refit(train):
    thr = {}
    for k in PUB:
        pres = [r[k] for r in train if r["present"] and r[k] is not None]
        alone = [r[k] for r in train if not r["present"] and not r["gated"]
                 and failing(r, PUB) == [k]]
        if not pres or not alone:
            thr[k] = PUB[k]
            continue
        hi, lo = min(pres), max(alone)
        thr[k] = 0.5*(hi+lo) if lo < hi else PUB[k]
    return thr


def km(a, b):
    p1, p2 = math.radians(a["lat"]), math.radians(b["lat"])
    dl = math.radians(b["lon"]-a["lon"])
    h = math.sin((p2-p1)/2)**2 + math.cos(p1)*math.cos(p2)*math.sin(dl/2)**2
    return 2*6371.0*math.asin(min(1.0, math.sqrt(h)))


def blocks(rows):
    """Single-linkage clusters at LINK_KM, by union-find."""
    parent = list(range(len(rows)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    for i in range(len(rows)):
        for j in range(i+1, len(rows)):
            if km(rows[i], rows[j]) <= LINK_KM:
                parent[find(i)] = find(j)
    groups = {}
    for i in range(len(rows)):
        groups.setdefault(find(i), []).append(i)
    return list(groups.values())


def run(rows, folds, label):
    wrong = []
    for test in folds:
        tset = set(test)
        thr = refit([r for i, r in enumerate(rows) if i not in tset])
        for i in test:
            if viable(rows[i], thr) != rows[i]["present"]:
                wrong.append(rows[i]["name"])
    n = len(rows)
    print(f"{label:16s} {n-len(wrong)}/{n} ({(n-len(wrong))/n*100:.1f}%)"
          f"  misses: {', '.join(sorted(wrong)) or 'none'}")
    return wrong


def main():
    rows = site_table()
    pub_ok = sum(viable(r, PUB) == r["present"] for r in rows)
    print(f"published thresholds   {pub_ok}/{len(rows)}")
    thr = refit(rows)
    fit_ok = [r["name"] for r in rows if viable(r, thr) != r["present"]]
    print("midpoint refit on all  " + ", ".join(f"{k} {v:.3f}" for k, v in thr.items()))
    print(f"                       {len(rows)-len(fit_ok)}/{len(rows)}"
          f"  misses: {', '.join(fit_ok) or 'none'}")
    run(rows, [[i] for i in range(len(rows))], "leave-one-out")
    bl = blocks(rows)
    print(f"spatial blocks: {len(bl)} at {LINK_KM:.0f} km single linkage")
    run(rows, bl, "blocked")


if __name__ == "__main__":
    main()
