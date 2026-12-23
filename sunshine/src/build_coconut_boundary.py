#!/usr/bin/env python3
"""Rebuild the coconut boundary from the published 0.25 deg temperature planes.

The previous generator was not kept, so this one reads the shipped data file
and is self-contained.

Input   sunshine/coconut_temp_025_v3.b64   gzip+base64, 4 varint planes
        [L1 freeze minimum, L2 coldest-month mean (land-capped),
         L3 annual mean, L4 winter warmth+light], Int16 tenths of degC,
        720x1440 on a 0.25 deg grid, row 0 = 90N, col 0 = 180W.

Output  sunshine/coconut_boundary_v4.geojson.gz.b64
        a single MultiLineString feature named boundary_S0.

The v3 line carried an uncertainty ribbon drawn at S = +-1, which made
marginal places read as "maybe". This version emits one decisive line.

Criteria (all must hold). Thresholds are a self-sustaining-in-the-wild line,
deliberately stricter than bare survival:

  L1 >= +2.0 degC   1-in-10-year coldest night. PalmTalk's long-term-survival
                    floor is USDA 10a (-1.1 degC); +2.0 is the 10a/10b edge,
                    chosen because sites sitting at the 10a floor (Mexicali,
                    Brownsville) are repeatedly killed back rather than
                    persisting.
  L2 >= 18.0 degC   coldest-month mean. The forum rule of thumb for bare
                    survival is 60 F = 15.6 degC; 18 degC is the classical
                    tropical threshold and is what separates places where
                    coconuts persist unaided from places where they are
                    replanted after each freeze (Tampa, Brownsville).
  L3 >= 23.0 degC   annual mean. Coconuts need ~22 degC to flourish; 23 keeps
                    Honolulu (23.8), Cairns (23.9) and Rio (23.8) inside.
  L4 >= 30.0        coldest-quarter mean degC + 2 x sunshine h/day. Guards
                    warm-but-dark winters. Lagos (32.3) is the binding real
                    site, so the threshold sits below it.

All four are non-redundant on the global grid; L1 is uniquely decisive on
only 357 cells but those sit on the Gulf coast and in subtropical South
America, which is exactly the margin this map is asked about.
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
SMOOTH_SIGMA = 1.0          # cartographic only; does not widen into a band

THRESHOLDS = {"L1": 2.0, "L2": 18.0, "L3": 23.0, "L4": 30.0}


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


def margin_field(planes):
    """S = min over criteria of (value - threshold). S >= 0 is viable."""
    l1, l2, l3, l4 = planes
    return np.minimum.reduce([
        l1 - THRESHOLDS["L1"],
        l2 - THRESHOLDS["L2"],
        l3 - THRESHOLDS["L3"],
        l4 - THRESHOLDS["L4"],
    ])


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


def main():
    src = os.path.join(SUNSHINE, "coconut_temp_025_v3.b64")
    planes = load_planes(src)
    S = margin_field(planes)
    viable = S >= 0
    print(f"viable cells: {viable.sum():,} / {viable.size:,} ({viable.mean():.2%})")

    lines = contours_lonlat(gaussian_filter(S, SMOOTH_SIGMA))
    pts = sum(len(line) for line in lines)
    print(f"boundary: {len(lines)} polylines, {pts:,} vertices")

    gj = {
        "type": "FeatureCollection",
        "properties": {
            "criteria": THRESHOLDS,
            "rule": "S = min(L1-2.0, L2-18.0, L3-23.0, L4-30.0); viable where S >= 0",
            "smoothing_sigma_cells": SMOOTH_SIGMA,
            "note": "Single decisive line. No uncertainty band.",
        },
        "features": [{
            "type": "Feature",
            "properties": {"name": "boundary_S0"},
            "geometry": {"type": "MultiLineString", "coordinates": lines},
        }],
    }
    blob = gzip.compress(json.dumps(gj, separators=(",", ":")).encode(), 9)
    out = os.path.join(SUNSHINE, "coconut_boundary_v4.geojson.gz.b64")
    with open(out, "w") as f:
        f.write(base64.b64encode(blob).decode())
    print(f"wrote {out} ({os.path.getsize(out)/1e3:.0f} kB base64)")


if __name__ == "__main__":
    main()
