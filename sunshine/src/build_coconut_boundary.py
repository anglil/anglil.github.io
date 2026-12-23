#!/usr/bin/env python3
"""Rebuild the coconut boundary from the published 0.25 deg temperature planes.

The previous generator was not kept, so this one reads the shipped data file
and is self-contained.

Input   sunshine/coconut_temp_025_v3.b64   gzip+base64, 4 varint planes
        [L1 freeze minimum, L2 coldest-month mean (land-capped),
         L3 annual mean, L4 winter warmth+light], Int16 tenths of degC,
        720x1440 on a 0.25 deg grid, row 0 = 90N, col 0 = 180W.

Output  sunshine/coconut_boundary_v7.geojson.gz.b64
        a single MultiLineString feature named boundary_S0.

The v3 line carried an uncertainty ribbon drawn at S = +-1, which made
marginal places read as "maybe". This version emits one decisive line.

Criteria (all must hold). Thresholds are bare survival, taken from the
botanical literature and checked against palmtalk.org field reports rather
than from fruiting-quality optima. All six are temperature-derived; elevation
is gone.

  L1 >= +3.5 degC   1-in-10-year coldest night. The species profile gives a
                    minimum tolerated temperature of 0 degC and a 4-12 degC
                    stress range; freezing is the kill mechanism, so the
                    decadal cold night must clear it with margin. This one
                    criterion is what separates Zhanjiang (+5.3, never
                    freezes) from Brownsville (-0.4) and Tampa (+1.6), whose
                    coldest-month means are nearly identical to it.
  L2 >= 15.0 degC   coldest-month mean. Inflorescences abort below 15 degC,
                    so below this a stand cannot reproduce and is not
                    self-sustaining even where mature palms survive. An
                    earlier 18 degC was a fruiting-quality number and wrongly
                    excluded Hainan and the Leizhou peninsula. Binds at
                    Beihai (15.0); this is what removes Perth (13.1), Sydney
                    (12.6), San Diego (13.4) and Malta (13.3).
  L3 >= 18.0 degC   annual mean, a heat-sum floor. Lowered from 22: once the
                    coldest month clears 15 degC, a low annual mean means
                    cool summers rather than cold winters, which slows growth
                    without killing. 22 was double-counting winter cold and
                    excluded equable oceanic climates where coconuts do grow
                    -- the Canaries, Madeira, Bermuda and coastal Peru, all of
                    which have a tiny annual swing and never freeze.
  L4 >= 27.0        coldest-quarter mean degC + 2 x sunshine h/day. Sunshine
                    of about 2000 h/yr is a stated prerequisite; this guards
                    warm-but-dark winters (Taipei 20.9 fails on light alone)
                    and removes Nairobi (25.7).
  DR <= 13.5 degC   mean diurnal range (WorldClim bio2), the oceanicity axis.
                    This replaces the elevation criterion, which was only ever
                    a crude proxy for it. A monthly mean cannot see how far
                    the air swings within a day; equable maritime coasts that
                    carry coconuts (Funchal 5.2, Bermuda 5.2, Zhanjiang 6.4,
                    Lima 6.5) sit far below continental and highland sites at
                    the same annual mean. It removes tropical highlands
                    without appealing to altitude, and it is what excludes
                    Mexicali (16.8) and La Paz BCS. Binds at Kalbarri (13.4).
  WQ >= 20.0 degC   warmest-quarter mean (bio10), a growing-season floor.
                    Binds at Funchal (20.5) and removes Dalat (19.9).

Vapour-pressure deficit was built and tested as a seventh axis (see
build_vpd_layer.py, whose planes are still produced) on the assumption that
Geraldton had to be excluded. It does not: palmtalk.org reports fruiting
specimens at Geraldton and puts the Western Australian limit at Kalbarri and
south of it, so Geraldton, Kalbarri and Carnarvon are all coconut country and
the map should admit them. With that corrected, VPD excludes nothing the six
criteria above do not, and a flat VPD ceiling is in any case unworkable --
Chennai peaks at 3.55 kPa and Yangon at 3.73, both above Geraldton's 3.23.

Known limits. Walvis Bay is admitted; the Benguela coast is frost-free and
mild by every monthly statistic here, and what actually rules coconuts out
there is a 15 degC sea, which no air-temperature plane sees. Baguio is
admitted because a 0.25 deg cell averages its massif with the coconut
lowlands around it -- a resolution limit, not a threshold error.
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

THRESHOLDS = {"L1": 3.5, "L2": 15.0, "L3": 18.0, "L4": 27.0,
              "DR": 13.5, "WQ": 20.0}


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
    dr, wq = bio
    return np.minimum.reduce([
        l1 - THRESHOLDS["L1"],
        l2 - THRESHOLDS["L2"],
        l3 - THRESHOLDS["L3"],
        l4 - THRESHOLDS["L4"],
        THRESHOLDS["DR"] - dr,
        wq - THRESHOLDS["WQ"],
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
    bio = load_scaled(os.path.join(SUNSHINE, "coconut_bio_025_v1.b64"), 2, 10.0)
    S = margin_field(planes, bio)
    viable = S >= 0
    print(f"viable cells: {viable.sum():,} / {viable.size:,} ({viable.mean():.2%})")

    lines = contours_lonlat(gaussian_filter(S, SMOOTH_SIGMA))
    pts = sum(len(line) for line in lines)
    print(f"boundary: {len(lines)} polylines, {pts:,} vertices")

    gj = {
        "type": "FeatureCollection",
        "properties": {
            "criteria": THRESHOLDS,
            "rule": "S = min(L1-3.5, L2-15.0, L3-18.0, L4-27.0, 13.5-DR, WQ-20.0); viable where S >= 0",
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
    out = os.path.join(SUNSHINE, "coconut_boundary_v7.geojson.gz.b64")
    with open(out, "w") as f:
        f.write(base64.b64encode(blob).decode())
    print(f"wrote {out} ({os.path.getsize(out)/1e3:.0f} kB base64)")


if __name__ == "__main__":
    main()
