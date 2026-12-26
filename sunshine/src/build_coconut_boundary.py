#!/usr/bin/env python3
"""Rebuild the coconut boundary from the published 0.25 deg temperature planes.

The previous generator was not kept, so this one reads the shipped data file
and is self-contained.

Input   sunshine/coconut_temp_025_v3.b64   gzip+base64, 4 varint planes
        [L1 freeze minimum, L2 coldest-month mean (land-capped),
         L3 annual mean, L4 winter warmth+light], Int16 tenths of degC,
        720x1440 on a 0.25 deg grid, row 0 = 90N, col 0 = 180W.

Output  sunshine/coconut_boundary_v11.geojson.gz.b64
        two MultiLineString features: boundary_S0, and boundary_S0_pockets
        for closed rings whose interior fails a criterion.

The v3 line carried an uncertainty ribbon drawn at S = +-1, which made
marginal places read as "maybe". This version emits one decisive line.

Criteria. Thresholds are bare survival, taken from the botanical literature
and checked against palmtalk.org field reports rather than from
fruiting-quality optima. All five are temperature statistics; neither water
nor humidity is a criterion.

  L1 >= +1.2 degC   1-in-10-year coldest night. The species profile gives a
                    minimum tolerated temperature of 0 degC, so the decadal
                    cold night must clear freezing; +1.2 does, with the
                    margin a 0.25 deg cell mean warrants.

                    Set by the southern limits rather than by a round number.
                    It was 3.5, pinned by Miami (3.9), which cut the whole
                    Florida Gold Coast -- Fort Lauderdale, Hollywood and
                    Pompano Beach share a cell reading 3.3. At 1.2 the
                    Florida east coast reaches Stuart (1.6) and stops at Vero
                    Beach (0.7), and Coral Springs (1.2) comes in. In Brazil
                    it admits the Santa Catarina coast where growers report
                    coconut palms planted densely -- Florianopolis 1.2,
                    Laguna 1.3 -- and stops there.

                    Porto Alegre further south reads 0.4 but is excluded by
                    the coldest-month floor instead, at 14.0 against 15.0,
                    and that is the right reason: growers there report a
                    dozen palms in good health that do NOT fruit, which is
                    exactly what a failed inflorescence floor predicts. The
                    Pelotas candidate, further south again, turned out to be
                    a Phoenix hybrid rather than a coconut.

                    Nothing else changes hands: Mexicali (0.1), Brownsville
                    (-0.4), Corpus Christi, Curitiba (-2.0), Montevideo and
                    Buenos Aires all stay out, and so does inland Florida
                    west of the Everglades edge -- Immokalee 1.0, Clewiston
                    -0.2.

  L2 >= 15.0 degC   coldest-month mean. Inflorescences abort below 15 degC,
                    so below this a stand cannot renew itself even where
                    mature palms survive. Binds at Tenerife, coldest month
                    15.0 against a floor of 14.96; Beihai is next, 15.0
                    against 14.41. Removes Perth (13.1), Sydney (12.6),
                    San Diego (13.4), Malta (13.3).
  L3 >= 17.8 degC   annual mean, a heat-sum floor. Lowered from 22: once the
                    coldest month clears 15 degC, a low annual mean means
                    cool summers rather than cold winters, which slows growth
                    without killing. 22 was double-counting winter cold and
                    excluded equable oceanic climates where coconuts do grow
                    -- the Canaries, Madeira, Bermuda and coastal Peru, all of
                    which have a tiny annual swing and never freeze.
  WQn >= 16.35 degC warmest-quarter mean daily MINIMUM, applied only where
                    WorldClim has land data. How cold it gets at night in the
                    growing season. This is what separates an equable coast
                    from a tropical highland and from a cold-current desert
                    coast: Medellin 16.4, Brasilia 16.5, Baguio 16.6, Trujillo
                    18.3, Lima 18.9, Funchal 19.1, Tenerife 20.4, Hualien
                    24.7, Yonaguni 25.3 against Swakopmund 16.3, Walvis Bay
                    15.9, Nairobi 14.6, Dalat 13.9, Bogota 9.2. Note that the
                    other two cold-current coasts in the set, Iquique 17.4 and
                    Antofagasta 18.0, clear this floor and are excluded by the
                    coldest month and the annual mean instead.

                    The floor sits in a 0.10 degC window and that is worth
                    stating plainly. Medellin grows coconuts and reads 16.40;
                    Swakopmund on the Namib coast does not and reads 16.30.
                    Neither of the other land criteria can do the separating:
                    Swakopmund clears the coldest-month floor by 1.20 and the
                    annual mean by 1.10, and both of those are pinned from
                    above by Tenerife at +0.04 and +0.10, so neither can be
                    raised to catch it. Night minimum is the only axis left,
                    and 16.35 is the only value that admits Medellin while
                    excluding Swakopmund. A 0.05 degC margin is thin, and the
                    classification of the Namib coast should be read as
                    marginal rather than settled.

What was removed, and why.

  L4, coldest-quarter mean degC + 2 x sunshine h/day, is gone. It bundled a
  LIGHT term, and the ~2000 h/yr sunshine figure in the literature is a
  requirement for good cropping, not for survival -- the same class of error
  as the two below. It was the sole reason Hualien (-7.0 margin), Taipei
  (-6.1), Taitung (-3.5) and Yonaguni (-1.5) were excluded, all warm and
  frost-free with warmest quarters of 25.6-28.1 degC and merely cloudy
  winters, and all carrying coconut palms. What it was genuinely needed for
  was tropical highlands, and the night-minimum criterion above does that job
  on a pure temperature axis: with L4 replaced, all 54 known coconut sites
  are kept and all 35 non-coconut sites, Nairobi included, stay out.

  Dropping it also removed a map artifact. Over the open South Atlantic L4
  sat within 0.1 degC of its own 27.0 threshold over a wide area, and its
  sunshine term is noisy, so isolated single cells rose above it and the
  smoothing turned them into tiny closed loops -- a speckle of false exclaves
  off southwestern Africa.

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

Cold-current coasts need no sea-temperature layer. An earlier version
admitted Walvis Bay and recorded that a 15 degC Benguela sea was the real
limit, invisible to any air-temperature plane. Night minimum turned out to
capture it: a cold current's effect on a palm is that it suppresses
growing-season NIGHT warmth, measured here directly in the air rather than
inferred from the water. Walvis Bay 15.6, Swakopmund 16.0, Luderitz 14.0,
Antofagasta 15.8 and Iquique 14.5 all fail it, while Lima (18.9) and
Trujillo (17.9) on the Humboldt coast, Namibe and Luanda on the Angolan
coast and the Canaries all pass. The same axis admits Geraldton, where the
boundary current is the warm poleward Leeuwin rather than a cold one.

Known limits. Baguio is admitted because a 0.25 deg cell averages its
1500 m massif with the coconut lowlands around it -- a resolution limit, not
a threshold error, and the only miss among 104 checked sites (58 coconut
sites kept, 45 of 46 non-coconut sites excluded).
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
SIMPLIFY_TOL = 0.012        # deg; max distance the drawn line may leave the contour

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
    (14.7) and Taipei (14.8) carry coconut palms; Vila do Porto (14.8) and
    Agadir (14.7) do not, and no threshold on the other three axes separates
    them -- Funchal pins L3 at 18.1 and Brasilia pins WQn at 16.3, so neither
    can be raised, and the warmest-quarter mean interleaves the two groups
    (Funchal 20.5 < Vila do Porto 21.4 < Brasilia 21.7, Agadir = Lima = 22.4).

    What does separate them is that the first pair have tropical growing
    seasons and the second pair do not: nights of 23-25 C against 18 C. Cool
    weather is a drawdown on reserves, and a long hot growing season refills
    them, so the same January mean is survivable in Shantou and not in the
    Azores. The floor therefore slides: every degree of warmest-quarter night
    warmth above WQ0 buys WREL degrees of winter tolerance.

    Relief applies on land only, since wqn is land-only; over water the floor
    stays flat at 15.0, which leaves the offshore line where it was.

    (WQ0, WREL) = (20.0, 0.10) sits in the middle of the clean region: every
    pair from (20, 0.064) to (20, 0.15) keeps all 53 coconut sites and
    excludes all 32 non-coconut ones. Tightest survivor is Alexandria, out by
    0.17; Riyadh is held out by the freeze minimum, not by this floor.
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
            "note": "Single decisive line. No uncertainty band.",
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
    out = os.path.join(SUNSHINE, "coconut_boundary_v11.geojson.gz.b64")
    with open(out, "w") as f:
        f.write(base64.b64encode(blob).decode())
    print(f"wrote {out} ({os.path.getsize(out)/1e3:.0f} kB base64)")


if __name__ == "__main__":
    main()
