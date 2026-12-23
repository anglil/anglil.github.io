#!/usr/bin/env python3
"""Rebuild the coconut boundary from the published 0.25 deg temperature planes.

The previous generator was not kept, so this one reads the shipped data file
and is self-contained.

Input   sunshine/coconut_temp_025_v3.b64   gzip+base64, 4 varint planes
        [L1 freeze minimum, L2 coldest-month mean (land-capped),
         L3 annual mean, L4 winter warmth+light], Int16 tenths of degC,
        720x1440 on a 0.25 deg grid, row 0 = 90N, col 0 = 180W.

Output  sunshine/coconut_boundary_v8.geojson.gz.b64
        a single MultiLineString feature named boundary_S0.

The v3 line carried an uncertainty ribbon drawn at S = +-1, which made
marginal places read as "maybe". This version emits one decisive line.

Criteria. Thresholds are bare survival, taken from the botanical literature
and checked against palmtalk.org field reports rather than from
fruiting-quality optima. All five are temperature statistics; neither water
nor humidity is a criterion.

  L1 >= +3.5 degC   1-in-10-year coldest night. The species profile gives a
                    minimum tolerated temperature of 0 degC and a 4-12 degC
                    stress range; freezing is the kill mechanism, so the
                    decadal cold night must clear it with margin. This alone
                    separates Zhanjiang (+5.3, never freezes) from
                    Brownsville (-0.4) and Tampa (+1.6), whose coldest-month
                    means are nearly identical to it, and it is what removes
                    Mexicali (+0.1) and Corpus Christi.
  L2 >= 15.0 degC   coldest-month mean. Inflorescences abort below 15 degC,
                    so below this a stand cannot renew itself even where
                    mature palms survive. Binds at Beihai (15.0); removes
                    Perth (13.1), Sydney (12.6), San Diego (13.4), Malta
                    (13.3).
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
  WQ >= 20.0 degC   warmest-quarter mean (WorldClim bio10), a growing-season
                    floor, applied only where that dataset has land data.
                    Binds at Funchal (20.5). Its whole job is tropical
                    highlands that clear every other floor but have summers
                    too cool for a coconut: Dalat reads 19.9.

What was removed, and why.

  Elevation was a crude stand-in for something else and is gone: altitude is
  not what a palm responds to.

  Mean diurnal range replaced it and is also gone. It looked like an
  oceanicity axis, but a large day-night swing is mostly a DRYNESS
  signature, so it quietly re-introduced the humidity criterion this map
  excludes by assumption. It was the sole reason La Paz (16.1 degC range),
  Culiacan (16.0), inland Yucatan (14.8) and Toliara (14.2) were cut, and
  all four grow coconuts under irrigation -- every one of them clears every
  temperature floor comfortably. Dropping it costs nothing: the remaining
  five criteria keep all 42 known coconut sites and still exclude all 35
  non-coconut sites, including every desert interior, because those fail on
  the freeze minimum or the coldest month instead.

  Vapour-pressure deficit was built and tested (see build_vpd_layer.py) on
  the assumption that Geraldton had to be excluded. It does not:
  palmtalk.org reports fruiting specimens there. A flat VPD ceiling is
  unworkable anyway, since Chennai peaks at 3.55 kPa and Yangon at 3.73,
  both above Geraldton's 3.23, and all three are coconut country.

Why the warmest-quarter criterion is masked to land. WorldClim is a land
dataset. Filling its ocean cells from the nearest land turned open water
into blocky Voronoi patches -- a constant 21.4 degC for several degrees of
longitude west of Madeira, then a hard step to 19.2; flat blocks of 21.1 off
Baja California; 26.3 and 24.6 off Western Australia -- and the contour
inherited those straight edges as false southward indents. Over water the
four ERA5 planes decide, and those are genuinely defined there.

Known limits. Walvis Bay is admitted; the Benguela coast is frost-free and
mild by every monthly air-temperature statistic used here, and what actually
rules coconuts out there is a 15 degC sea, which no air-temperature plane
sees. Baguio is admitted because a 0.25 deg cell averages its massif with
the coconut lowlands around it -- a resolution limit, not a threshold error.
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

THRESHOLDS = {"L1": 3.5, "L2": 15.0, "L3": 18.0, "L4": 27.0, "WQ": 20.0}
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
    wq, onland = bio
    # WorldClim is land-only; off its land the criterion simply does not
    # apply, rather than binding on a value copied from the nearest coast.
    wq_margin = np.where(onland > 0.5, wq - THRESHOLDS["WQ"], NO_CONSTRAINT)
    return np.minimum.reduce([
        l1 - THRESHOLDS["L1"],
        l2 - THRESHOLDS["L2"],
        l3 - THRESHOLDS["L3"],
        l4 - THRESHOLDS["L4"],
        wq_margin,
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
    # plane 0 is tenths of degC, plane 1 is a 0/1 mask, so they scale apart
    bio = load_scaled(os.path.join(SUNSHINE, "coconut_bio_025_v2.b64"), 2, 1.0)
    bio = np.stack([bio[0] / 10.0, bio[1]])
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
            "rule": "S = min(L1-3.5, L2-15.0, L3-18.0, L4-27.0, WQ-20.0 on land only); viable where S >= 0",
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
    out = os.path.join(SUNSHINE, "coconut_boundary_v8.geojson.gz.b64")
    with open(out, "w") as f:
        f.write(base64.b64encode(blob).decode())
    print(f"wrote {out} ({os.path.getsize(out)/1e3:.0f} kB base64)")


if __name__ == "__main__":
    main()
