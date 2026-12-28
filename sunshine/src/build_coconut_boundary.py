#!/usr/bin/env python3
"""Shared library for the coconut rule, plus a 0.25 deg reference build.

The published line is NOT made here. It comes from build_fine_coconut.py,
which evaluates the rule on 30 arc-sec cells and contours it on 1 arc-min
cells (sunshine/coconut_boundary_v13.geojson.gz.b64). That builder, and
check_sites.py, import their decoding, margin, contouring, ring
classification and simplification from this module, so the functions below
are the ones the shipped line is drawn with.

Inputs read by the functions here
  sunshine/coconut_temp_025_v3.b64  4 varint planes, Int16 tenths of degC,
      720x1440 on a 0.25 deg grid, row 0 = 90N, col 0 = 180W:
      L1 freeze minimum (1-in-10-year coldest night, ERA5 ~0.70 deg placed on
      the grid), L2 coldest-month mean (land-capped), L3 annual mean, and a
      retired fourth plane (winter warmth + light) that nothing reads.
  sunshine/coconut_bio_025_v3.b64   WorldClim 2.1 at 0.25 deg: warmest-
      quarter mean, a land flag, warmest-quarter mean daily minimum (WQn).

The rule (thresholds below; the narrative is on the page and in the paper)
  S = min(L1 - 1.2, L2 - L2floor, L3 - 17.8, WQn - 16.35), the last on land
  only, with L2floor = 15.0 - 0.10*max(0, WQn - 20.0) on land and 15.0 over
  water; viable where S >= 0 and the cool-wet gate does not fire. The gate --
  coldest quarter below 17.7 C AND above 135 mm a month -- needs WorldClim
  monthly temperature and rain at 2.5 arc-min, which only the fine build
  downloads, so margin_field() here does not apply it.

main() is a quick 0.25 deg reference: it contours margin_field() without the
gate and with vertex smoothing, and writes /tmp/coconut_boundary_025_reference
.geojson.gz.b64 for comparison only. It used to write coconut_boundary_v11 into
sunshine/, which nothing has loaded since v13.
"""
import base64
import gzip
import json
import os

import numpy as np
from scipy.ndimage import gaussian_filter
from skimage import measure

HERE = os.path.dirname(os.path.abspath(__file__))
SUNSHINE = os.path.dirname(HERE)
ROWS, COLS = 720, 1440
RES = 0.25
# deg; max distance the drawn line may leave the contour. Default for the
# 0.25 deg reference; the shipped v13 line passes its own, 0.006 (half a
# 30 arc-sec fine cell), from build_fine_coconut.SIMPLIFY_TOL.
SIMPLIFY_TOL = 0.012

THRESHOLDS = {"L1": 1.2, "L2": 15.0, "L3": 17.8, "WQN": 16.35,
              "WQ0": 20.0, "WREL": 0.10}
NO_CONSTRAINT = 99.0   # margin used where a land-only criterion does not apply


def varints(raw):
    b = np.frombuffer(raw, dtype=np.uint8).astype(np.int64)
    end = (b & 128) == 0
    starts = np.concatenate(([True], end[:-1]))
    grp = np.cumsum(starts) - 1
    idx = np.arange(b.size)
    pos_in = idx - idx[starts][grp]
    vals = np.zeros(grp[-1] + 1, dtype=np.int64)
    np.add.at(vals, grp, (b & 127) << (7 * pos_in))
    return (vals >> 1) ^ -(vals & 1)


def load_planes(path, nplanes=4):
    res = varints(gzip.decompress(base64.b64decode(open(path).read())))
    r = res[: nplanes * ROWS * COLS].reshape(nplanes, ROWS, COLS)
    # predictor v-(west+north-northwest) inverts to a 2-D prefix sum
    return r.cumsum(axis=1).cumsum(axis=2).astype(np.float32) / 10.0


def load_scaled(path, nplanes, scale):
    res = varints(gzip.decompress(base64.b64decode(open(path).read())))
    r = res[: nplanes * ROWS * COLS].reshape(nplanes, ROWS, COLS)
    return r.cumsum(axis=1).cumsum(axis=2).astype(np.float32) / scale


def margin_field(planes, bio):
    """S = min over criteria of (value - threshold). S >= 0 is viable.

    Each term is scaled so the margins are comparable in magnitude; since
    scaling is positive it leaves the S = 0 set identical and only affects
    how the smoothed contour is drawn.
    """
    l1, l2, l3, l4 = planes
    wq, onland, wqn = bio
    # WorldClim is land-only; off its land these criteria simply do not
    # apply, rather than binding on a value copied from the nearest coast.
    land = onland > 0.5
    return np.minimum.reduce([
        l1 - THRESHOLDS["L1"],
        l2 - l2_floor(wqn, land),
        l3 - THRESHOLDS["L3"],
        np.where(land, wqn - THRESHOLDS["WQN"], NO_CONSTRAINT),
    ])


def l2_floor(wqn, land):
    """Coldest-month floor, relaxed by growing-season night warmth.

    A flat 15.0 floor cannot be right for both halves of the margin. Shantou
    (14.7) has palms that persist unaided; Vila do Porto (14.8) and Agadir
    (14.7) do not, and no threshold on the other three axes separates them --
    Tenerife and Funchal pin L3 (17.9, 18.1) and Medellin and Brasilia pin WQn
    (16.43, 16.5 at 30 arc-sec), so neither can be raised, and the
    warmest-quarter mean interleaves the groups (Funchal 20.5 < Vila do Porto
    21.4 < Brasilia 21.7, Agadir = Lima = 22.4). Taipei (14.8) clears the
    slid floor too and is excluded by the cool-wet gate instead.

    What does separate them is that Shantou has a tropical growing season
    and the other two do not: nights near 25 C against 18 C. Cool
    weather is a drawdown on reserves, and a long hot growing season refills
    them, so the same January mean is survivable in Shantou and not in the
    Azores. The floor therefore slides: every degree of warmest-quarter night
    warmth above WQ0 buys WREL degrees of winter tolerance.

    Relief applies on land only, since wqn is land-only; over water the floor
    stays flat at 15.0, which leaves the offshore line where it was.

    (WQ0, WREL) = (20.0, 0.10) sits inside the clean region: with WQ0 at 20,
    every WREL from 0.062 to 0.181 gives the same verdict on all 91 check
    sites (scored at 30 arc-sec). The nearest exclusion is Alexandria, out by
    0.18; Riyadh is held out by the freeze minimum, not by this floor.
    """
    return THRESHOLDS["L2"] - THRESHOLDS["WREL"] * np.maximum(
        0.0, wqn - THRESHOLDS["WQ0"]) * land


def contours_lonlat(field, level=0.0, pad=16):
    """Zero contour as [[lon,lat],...] polylines, wrapping the antimeridian."""
    wide = np.concatenate([field[:, -pad:], field, field[:, :pad]], axis=1)
    lines = []
    for c in measure.find_contours(wide, level):
        rr, cc = c[:, 0], c[:, 1]
        lat = 90.0 - (rr + 0.5) * RES
        lon = -180.0 + (cc - pad + 0.5) * RES
        keep = (lon >= -180.0 - RES) & (lon <= 180.0 + RES)
        if keep.sum() < 2:
            continue
        lon = np.clip(lon, -180.0, 180.0)
        seg = [[round(float(x), 4), round(float(y), 4)] for x, y in zip(lon[keep], lat[keep])]
        # split where the clip created a jump across the seam
        run = [seg[0]]
        for prev, cur in zip(seg, seg[1:]):
            if abs(cur[0] - prev[0]) > 180.0:
                if len(run) > 1:
                    lines.append(run)
                run = [cur]
            else:
                run.append(cur)
        if len(run) > 1:
            lines.append(run)
    return lines


def interior_cell_values(a, S, i0, i1, j0, j1, max_rows=256, max_vals=40000):
    """S at the cell centres strictly inside a closed ring.

    Same set of cells the bounding-box ray cast used to build, but gathered
    one scan row at a time. The old version allocated the ring's whole
    bounding box and then looped over every segment in Python, costing
    len(ring) x bbox cells: fine for the small pockets a 2.5 arc-min grid
    produces, hopeless at 1 arc-min, where one large ring is ~10^4 vertices
    over ~10^8 cells and the build ran 50 minutes without finishing.

    Rows beyond max_rows are sampled evenly rather than all visited; the
    classifier only needs the sign of the median, and a few hundred rows
    estimate that as well as ten thousand do.
    """
    lat, lon = a[:, 1], a[:, 0]
    rows = np.arange(i0, i1 + 1)
    if rows.size > max_rows:
        rows = rows[np.linspace(0, rows.size - 1, max_rows).astype(int)]
    x1, y1, x2, y2 = lon[:-1], lat[:-1], lon[1:], lat[1:]
    dy = np.where(y2 == y1, 1e-18, y2 - y1)
    out, total = [], 0
    for i in rows:
        py = 90.0 - (i + 0.5) * RES
        cond = (y1 > py) != (y2 > py)
        if not cond.any():
            continue
        with np.errstate(divide="ignore", invalid="ignore"):
            xi = np.sort(((x2 - x1) * (py - y1) / dy + x1)[cond])
        n = (xi.size // 2) * 2
        for k in range(0, n, 2):
            ja = int(np.ceil((xi[k] + 180.0) / RES - 0.5))
            jb = int(np.floor((xi[k + 1] + 180.0) / RES - 0.5))
            ja, jb = max(ja, j0), min(jb, j1)
            if jb < ja:
                continue
            v = S[i, ja:jb + 1]
            out.append(v)
            total += v.size
            if total >= max_vals:
                return np.concatenate(out)
    return np.concatenate(out) if out else np.empty(0, dtype=S.dtype)


def split_rings(lines, S):
    """Split the contour into the outer line and closed excluded pockets.

    A bare line cannot say which side of it is viable. Most closed rings on
    this map are not islands of viability at all -- they are pockets that
    fail a criterion inside an otherwise viable surround, and a reader has no
    way to tell the two apart. Sao Miguel and Santa Maria in the Azores are
    exactly that: the sea around them clears every criterion, the islands
    themselves miss the coldest-month floor, so the line wraps around them
    and reads as though it were enclosing them as suitable.

    Classify each closed ring by the sign of S strictly inside it, using the
    field itself rather than the ring's centroid, which for a crescent can
    fall outside the ring.
    """
    outer, pockets = [], []
    for ln in lines:
        a = np.array(ln)
        closed = len(a) > 4 and float(np.hypot(*(a[0] - a[-1]))) < RES * 2
        if not closed:
            outer.append(ln)
            continue
        lon, lat = a[:, 0], a[:, 1]
        j = np.clip(((lon + 180.0) / RES).astype(int), 0, COLS - 1)
        i = np.clip(((90.0 - lat) / RES).astype(int), 0, ROWS - 1)
        i0, i1, j0, j1 = i.min(), i.max(), j.min(), j.max()
        if i1 <= i0 or j1 <= j0:
            # a ring thinner than a cell in either axis: kept as it was,
            # since this guard is what the shipped line was drawn with
            outer.append(ln)
            continue
        vals = interior_cell_values(a, S, i0, i1, j0, j1)
        if vals.size == 0:
            outer.append(ln)
            continue
        (pockets if np.median(vals) < 0 else outer).append(ln)
    return outer, pockets


def smooth_polyline(line):
    """Thin the contour's vertices without moving the line.

    This used to round corners with two Chaikin passes. Chaikin cuts corners,
    and on a contour threading a one-cell-wide strip it cut them hard: the
    line moved up to 0.17 deg, about 19 km, enough to pull Hualien inside the
    Central Mountain Range pocket even though its own cell sits at +0.90.
    marching-squares already interpolates within each cell, so the raw contour
    is piecewise-linear rather than a staircase and needs no rounding. Only
    Douglas-Peucker remains, and that is bounded: no point of the result lies
    further than `tol` from the original line.
    """
    return simplify(np.asarray(line, dtype=float))


def simplify(a, tol=SIMPLIFY_TOL):
    """Douglas-Peucker, iterative: drops vertices redundant at display scale
    without moving the line more than tol degrees (about 1.3 km)."""
    a = np.asarray(a, dtype=float)
    if len(a) < 3:
        return [[round(float(x), 4), round(float(y), 4)] for x, y in a]
    keep = np.zeros(len(a), bool)
    keep[0] = keep[-1] = True
    stack = [(0, len(a) - 1)]
    while stack:
        i, j = stack.pop()
        if j <= i + 1:
            continue
        seg = a[j] - a[i]
        L = float(np.hypot(*seg))
        if L < 1e-12:
            d = np.hypot(*(a[i + 1:j] - a[i]).T)
        else:
            v = a[i + 1:j] - a[i]
            # 2-D cross product; np.cross dropped 2-D vectors in numpy 2
            d = np.abs(seg[0] * v[:, 1] - seg[1] * v[:, 0]) / L
        k = int(np.argmax(d))
        if d[k] > tol:
            keep[i + 1 + k] = True
            stack.append((i, i + 1 + k))
            stack.append((i + 1 + k, j))
    out = a[keep]
    return [[round(float(x), 4), round(float(y), 4)] for x, y in out]


def main():
    src = os.path.join(SUNSHINE, "coconut_temp_025_v3.b64")
    planes = load_planes(src)
    # planes 0 and 2 are tenths of degC, plane 1 is a 0/1 mask
    bio = load_scaled(os.path.join(SUNSHINE, "coconut_bio_025_v3.b64"), 3, 1.0)
    bio = np.stack([bio[0] / 10.0, bio[1], bio[2] / 10.0])
    S = margin_field(planes, bio)
    viable = S >= 0
    print(f"viable cells: {viable.sum():,} / {viable.size:,} ({viable.mean():.2%})")

    # Contour the classification itself, never a blurred copy of it. Blurring
    # the field before contouring biases the line against narrow viable strips
    # that run alongside steeply negative terrain: Peru's coastal desert is two
    # or three cells wide with the Andes at -18 just inland, so a sigma-1 blur
    # dragged Lima from +0.40 to -0.34 and drew the line out at sea, while the
    # hover verdict and the tint -- both computed from the real field -- still
    # said viable. The line is smoothed afterwards instead, along its own
    # vertices, which cannot move a cell from one side to the other.
    lines = [smooth_polyline(l) for l in contours_lonlat(S)]
    outer, pockets = split_rings(lines, S)
    pts = sum(len(line) for line in lines)
    print(f"boundary: {len(lines)} polylines, {pts:,} vertices "
          f"({len(outer)} outer, {len(pockets)} excluded pockets)")

    gj = {
        "type": "FeatureCollection",
        "properties": {
            "criteria": THRESHOLDS,
            "rule": ("S = min(L1-1.2, L2-L2floor, L3-17.8, WQn-16.35; the last on land only); "
                     "L2floor = 15.0 - 0.10*max(0, WQn-20.0) on land, 15.0 over water; "
                     "viable where S >= 0"),
            "simplify_tolerance_deg": SIMPLIFY_TOL,
            "note": ("0.25 deg reference without the cool-wet gate, for comparison "
                     "only; the published line is coconut_boundary_v13"),
        },
        "features": [{
            "type": "Feature",
            "properties": {"name": "boundary_S0"},
            "geometry": {"type": "MultiLineString", "coordinates": outer},
        }, {
            # closed rings whose interior FAILS a criterion: drawn dashed so a
            # loop around an island reads as excluded rather than suitable
            "type": "Feature",
            "properties": {"name": "boundary_S0_pockets"},
            "geometry": {"type": "MultiLineString", "coordinates": pockets},
        }],
    }
    blob = gzip.compress(json.dumps(gj, separators=(",", ":")).encode(), 9)
    out = "/tmp/coconut_boundary_025_reference.geojson.gz.b64"
    with open(out, "w") as f:
        f.write(base64.b64encode(blob).decode())
    print(f"wrote {out} ({os.path.getsize(out)/1e3:.0f} kB base64)")


if __name__ == "__main__":
    main()
