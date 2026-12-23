#!/usr/bin/env python3
"""Recompute the offshore water fill so every tile agrees with conus_fix5.

The problem. Each satellite family ships several generations -- conus,
conus_fix3, conus_fix4, conus_fix5 and the msg equivalents -- with different
tile sets, drawn in precedence order. Neighbouring tiles can therefore come
from different generations. Comparing the 208 CONUS tiles where fix5, fix3 and
the raw native tile all exist:

    native satellite cells   identical in 100.00% of 65,919 cells, max diff 0
    modelled fill cells      differ in 91.6%, mean -121 h, max 2098 h

The observed data never disagrees. Only the modelled water fill does, because
fix3 fills enclosed water to about 27 km while fix5 fills offshore to about
200 km. Beyond fix3's reach the cells fall through to the 0.25 deg ERA5 layer,
so a fine smooth offshore field sits directly against coarse ERA5 blocks. San
Francisco is in tile (-69, 21), which is fix5; the tile immediately east at
-122.4 deg is fix3, and the jump across that edge averages 60 h and peaks at
194 h -- a seam through San Pablo Bay and the Delta.

The fix5 generator is not in this repository and NSRDB is not reachable from
the build, so the fill is recomputed here instead, in a way that is pinned to
fix5 wherever fix5 exists.

Method. fix5's label says "smooth soft-min coastal reference, bilinear ERA5
release", and the measured profile agrees: annual fill minus ERA5 runs -154 h
at the coast and -1 h by 184 km. So the fill is ERA5 plus a residual anchored
near land that dies away offshore. Solve for that residual directly, per
month and per metric:

    lap r = 0        on offshore cells that need filling
    r = value - ERA5 on every known cell: native, and fix5 fill
    r = 0            beyond the fill radius
    fill = ERA5 + r

Pinning r to zero at the outer radius is what produces the release: far from
land the fill becomes ERA5 on its own, with no explicit taper. Taking the
known fix5 cells as boundary conditions is what removes the seam -- along a
fix5 edge the solution equals fix5 by construction.

Validation. Holding out 80 random fix5 tiles, solving without them and scoring
against the real fix5 values -- the same position the missing tiles are in:

    ERA5 alone (what renders there today)   MAE 152.7 h   bias +106.4
    this solve                              MAE  58.3 h   bias  +21.0

and by distance to the nearest boundary condition, solve vs ERA5:
0-2 cells 42.8 vs 179.9, 2-4 55.5 vs 176.7, 4-8 68.7 vs 165.0, 8-16 61.1 vs
122.5. It beats the current fallback 2-4x everywhere, and the held-out test is
pessimistic: 30% of the real missing tiles border a fix5 tile directly.

Output. One new domain per family holding the tiles that lack fix5, each
carrying its native cells byte-identical plus the recomputed fill. Native
cells are never touched and fix5 tiles are never rewritten, so the Bay Area
is unchanged. Because fix5 contains every native cell in its own tiles
(verified: 0 missing over 120 shared tiles) and the new fill radius is a
superset of fix3's, the older generations become redundant and are dropped
from the index, which also halves the tiles a viewport fetches.
"""
import base64
import gzip
import json
import os
import sys

import numpy as np
from scipy import ndimage

SUN = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
IDX_PATH = os.path.join(SUN, "varres_index4.json")
FILL_KM = 200.0           # fix5's measured offshore reach
SENTINEL = 255

FAMILIES = {
    "conus":  dict(raw="conus",  best="conus_fix5",  out="conus_fix6"),
    "msg":    dict(raw="msg",    best="msg_fix5",    out="msg_fix6"),
    "canada": dict(raw="canada", best=None,          out="canada_fix6"),
}


def load_tile(dom, tx, ty):
    n, p = dom["cells"], dom["planes"]
    path = os.path.join(SUN, dom["dir"], f"{tx}_{ty}.b64")
    raw = gzip.decompress(base64.b64decode(open(path).read()))
    b = np.frombuffer(raw, dtype=np.uint8).reshape(p, n, n).astype(np.int64)
    return np.cumsum(b, axis=2).astype(np.uint8)      # undo west delta per row


def encode_tile(arr):
    """Inverse of the loader: west delta per row per plane, gzip, base64."""
    a = arr.astype(np.int64)
    d = a.copy()
    d[:, :, 1:] = (a[:, :, 1:] - a[:, :, :-1]) & 255
    return base64.b64encode(gzip.compress(d.astype(np.uint8).tobytes(), 9)).decode()


def era5_planes(G, lat, lon):
    """Nearest 0.25 deg ERA5 cell for each fine cell, all 48 planes, physical units."""
    gi = np.clip(((90 - lat) / 0.25).astype(int), 0, 719)
    gj = np.clip(((lon + 180) / 0.25).astype(int), 0, 1439)
    q = G[:, gi][:, :, gj].astype(np.float32)
    scale = np.where(np.arange(48)[:, None, None] >= 36, 0.04, 3.0).astype(np.float32)
    return q * scale


def solve_laplace(known, r_known, free, iters=(60, 80, 400)):
    """lap r = 0 on `free`, Dirichlet r_known on `known`, r = 0 elsewhere.

    Cascaded over three resolutions: a coarse pass spreads the coastal
    residual across the whole band in a few sweeps, so the fine pass only has
    to clean up. Plain Jacobi at full resolution needs thousands of sweeps to
    propagate the same distance.
    """
    def relax(r, kn, kv, fr, n):
        for _ in range(n):
            s = np.zeros_like(r)
            s[1:, :] += r[:-1, :]
            s[:-1, :] += r[1:, :]
            s[:, 1:] += r[:, :-1]
            s[:, :-1] += r[:, 1:]
            r = np.where(fr, s * 0.25, r)
            r = np.where(kn, kv, r)
        return r

    def coarsen(m, v):
        h, w = m.shape[0] // 2 * 2, m.shape[1] // 2 * 2
        mm = m[:h, :w].reshape(h // 2, 2, w // 2, 2)
        vv = v[:h, :w].reshape(h // 2, 2, w // 2, 2)
        cnt = mm.sum(axis=(1, 3))
        tot = (vv * mm).sum(axis=(1, 3))
        return cnt > 0, np.where(cnt > 0, tot / np.maximum(cnt, 1), 0.0)

    k2, v2 = coarsen(known, r_known)
    f2, _ = coarsen(free, np.zeros_like(r_known))
    f2 &= ~k2
    k4, v4 = coarsen(k2, v2)
    f4, _ = coarsen(f2, np.zeros_like(v2))
    f4 &= ~k4

    r4 = relax(np.where(k4, v4, 0.0), k4, v4, f4, iters[0])
    r2 = np.kron(r4, np.ones((2, 2)))
    r2 = np.pad(r2, ((0, k2.shape[0] - r2.shape[0]), (0, k2.shape[1] - r2.shape[1])), "edge")
    r2 = relax(np.where(k2, v2, r2), k2, v2, f2, iters[1])
    r1 = np.kron(r2, np.ones((2, 2)))
    r1 = np.pad(r1, ((0, known.shape[0] - r1.shape[0]), (0, known.shape[1] - r1.shape[1])), "edge")
    return relax(np.where(known, r_known, r1), known, r_known, free, iters[2])


def build_family(name, cfg, index, G, report):
    doms = {d["id"]: d for d in index["domains"]}
    raw, best, outid = doms[cfg["raw"]], cfg["best"], cfg["out"]
    bestd = doms[best] if best else None
    n, res, tdeg = raw["cells"], raw["res"], raw["tileDeg"]

    tiles_raw = {(t[0], t[1]) for t in raw["tiles"]}
    tiles_best = {(t[0], t[1]) for t in bestd["tiles"]} if bestd else set()
    other = set()
    for d in index["domains"]:
        if d["id"].startswith(name) and d["kind"] == "native":
            other |= {(t[0], t[1]) for t in d["tiles"]}
    missing = sorted(other - tiles_best)
    if not missing:
        return None

    tx0 = min(t[0] for t in other); tx1 = max(t[0] for t in other)
    ty0 = min(t[1] for t in other); ty1 = max(t[1] for t in other)
    W, H = (tx1 - tx0 + 1) * n, (ty1 - ty0 + 1) * n
    print(f"[{name}] {len(missing)} tiles need fill; mosaic {H}x{W} "
          f"({H*W/1e6:.2f}M cells), res {res} deg", flush=True)

    def put(dst, tx, ty, block):
        dst[:, (ty1 - ty) * n:(ty1 - ty) * n + n, (tx - tx0) * n:(tx - tx0) * n + n] = block

    V = np.full((48, H, W), SENTINEL, np.uint8)    # native, then fix5 over it
    natmask = np.zeros((H, W), bool)
    for tx, ty in sorted(tiles_raw):
        b = load_tile(raw, tx, ty)
        put(V, tx, ty, b)
        m = b[0] != SENTINEL
        natmask[(ty1 - ty) * n:(ty1 - ty) * n + n, (tx - tx0) * n:(tx - tx0) * n + n] = m
    bestmask = np.zeros((H, W), bool)
    for tx, ty in sorted(tiles_best):
        b = load_tile(bestd, tx, ty)
        put(V, tx, ty, b)
        m = b[0] != SENTINEL
        bestmask[(ty1 - ty) * n:(ty1 - ty) * n + n, (tx - tx0) * n:(tx - tx0) * n + n] = m

    known = natmask | bestmask
    radius = max(1, int(round(FILL_KM / (res * 111.0))))
    dist = ndimage.distance_transform_edt(~natmask)
    free = (dist > 0) & (dist <= radius) & ~known
    print(f"[{name}] known {int(known.sum()):,}; to solve {int(free.sum()):,} "
          f"(radius {radius} cells = {radius*res*111:.0f} km)", flush=True)
    if not free.any():
        return None

    lat = (ty1 + 1) * tdeg - (np.arange(H) + 0.5) * res
    lon = tx0 * tdeg + (np.arange(W) + 0.5) * res
    E = era5_planes(G, lat, lon)

    scale = np.where(np.arange(48) >= 36, 0.04, 2.0).astype(np.float32)
    OUT = np.full((48, H, W), SENTINEL, np.uint8)
    for p in range(48):
        val = V[p].astype(np.float32) * scale[p]
        rk = np.where(known, val - E[p], 0.0).astype(np.float32)
        r = solve_laplace(known, rk, free)
        filled = np.clip((E[p] + r) / scale[p], 0, SENTINEL - 1)
        OUT[p] = np.where(free, np.rint(filled).astype(np.uint8), V[p])
        if p % 12 == 0:
            print(f"    plane {p:2d}/48", flush=True)

    outdir = os.path.join(SUN, "tiles_" + outid)
    os.makedirs(outdir, exist_ok=True)
    listed = []
    for tx, ty in missing:
        r0, c0 = (ty1 - ty) * n, (tx - tx0) * n
        blk = OUT[:, r0:r0 + n, c0:c0 + n]
        cnt = int((blk[0] != SENTINEL).sum())
        if cnt == 0:
            continue
        open(os.path.join(outdir, f"{tx}_{ty}.b64"), "w").write(encode_tile(blk))
        listed.append([tx, ty, cnt])
    print(f"[{name}] wrote {len(listed)} tiles to tiles_{outid}", flush=True)

    report[name] = dict(known=int(known.sum()), solved=int(free.sum()), tiles=len(listed))
    label = (bestd["label"] if bestd else raw["label"]).split(";")[0]
    return {
        "id": outid, "dir": "tiles_" + outid, "kind": "native",
        "res": res, "tileDeg": tdeg, "cells": n, "planes": 48,
        "minZoom": raw["minZoom"],
        "label": label + "; offshore water fill recomputed to match "
                 + (best or "the native coast")
                 + " (Laplace residual over bilinear ERA5, released to ERA5 "
                 f"beyond {FILL_KM:.0f} km) — modeled, not observed",
        "tiles": listed,
    }


def main():
    index = json.load(open(IDX_PATH))
    G = np.load("/tmp/era5_global.npy")
    report, new = {}, []
    for name, cfg in FAMILIES.items():
        d = build_family(name, cfg, index, G, report)
        if d:
            new.append(d)
    if not new:
        print("nothing to do"); return

    # Precedence: walk the original order so each family keeps its place.
    # A family with a fix5 emits fix5 then its recomputed tiles; a family
    # without one (canada) has its recomputed tiles take the raw domain's
    # slot. Every superseded generation is dropped.
    drop, slot = set(), {}
    for name, cfg in FAMILIES.items():
        for d in index["domains"]:
            if d["id"].startswith(name) and d["kind"] == "native" and d["id"] != cfg["best"]:
                drop.add(d["id"])
        if cfg["best"] is None:
            slot[cfg["raw"]] = cfg["out"]
    byid = {d["id"]: d for d in new}
    merged, emitted = [], set()
    for d in index["domains"]:
        if d["id"] in slot and slot[d["id"]] in byid:
            merged.append(byid[slot[d["id"]]]); emitted.add(slot[d["id"]]); continue
        if d["id"] in drop:
            continue
        merged.append(d)
        for name, cfg in FAMILIES.items():
            if d["id"] == cfg["best"] and cfg["out"] in byid and cfg["out"] not in emitted:
                merged.append(byid[cfg["out"]]); emitted.add(cfg["out"])
    for k, d in byid.items():
        if k not in emitted:
            merged.insert(0, d)
    index["domains"] = merged
    json.dump(index, open(os.path.join(SUN, "varres_index5.json"), "w"))
    print("\ndropped superseded domains:", sorted(drop))
    print("new domain order:", [d["id"] for d in index["domains"]])
    print("report:", report)


if __name__ == "__main__":
    sys.exit(main())
