#!/usr/bin/env python3
"""Evaluate the coconut rule on fine grids and write the shipped products.

Why. A 0.25 deg cell averages a valley with the ridges around it: Medellin
sits at 1,495 m on the floor of the Aburra valley, about 10 km wide, and
its cell averages 1,952 m. WorldClim at 10 arc-minutes (~18 km) cannot
resolve that valley either, so the error is in the source as much as in
the regrid.

What this does. Rebuilds the warmest-quarter night minimum from WorldClim
2.1 at 30 arc-sec with --arcsec30 (2.5 arc-min otherwise), decides the
cool-wet gate per 2.5 arc-min cell, evaluates the whole rule there, and
contours the line on 1 arc-min cells with --contour-sub=2. The tint is the
share of each 0.25 deg cell's land that passes.

What it does NOT do. The freeze minimum, coldest-month mean and annual mean
are ERA5 at 0.25 deg native; this repo has no builder for them and no CDS
credentials, so they are block-repeated to the fine grid rather than
refined. No lapse-rate downscaling is applied to them: that would invent
structure the source does not have. So fine detail enters only through the
two WorldClim terms -- the night minimum, which Medellin and Cali bind on,
and the gate.

Runs in CI (.github/workflows/build_fine_coconut.yml), where there is
network. Outputs:
  sunshine/coconut_frac_025_v1.b64              share of each 0.25 deg cell's land passing (the tint)
  sunshine/coconut_boundary_v13.geojson.gz.b64  the line, on 1 arc-min cells
  sunshine/coconut_gate_fine_v1.b64             the cool-wet gate, 2.5 arc-min bitmask
  sunshine/coconut_wet_025_v1.b64               the gate's two inputs as 0.25 deg land means
  sunshine/coconut_fine_sites.json              point verdicts on the check_sites.py list
"""
import base64
import gzip
import io
import json
import os
import urllib.request
import zipfile

import numpy as np

import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from build_coconut_boundary import load_planes

HERE = os.path.dirname(os.path.abspath(__file__))
SUNSHINE = os.path.dirname(HERE)

FINE = 24                      # subcells per degree: 2.5 arc-min
H, W = 180*FINE, 360*FINE      # 4320 x 8640
K = FINE // 4                  # 6 fine cells per 0.25 deg cell
ROWS, COLS = 720, 1440

BASE = "https://geodata.ucdavis.edu/climate/worldclim/2_1/base/"
URLS = {"tavg": BASE + "wc2.1_2.5m_tavg.zip", "tmin": BASE + "wc2.1_2.5m_tmin.zip",
        "prec": BASE + "wc2.1_2.5m_prec.zip"}
# 30 arc-sec is 25x the cells of 2.5 arc-min. Only tmin is fetched at that
# size: the warmest-quarter index is a seasonal phase that barely moves over
# a few km, so it is taken from the 2.5 arc-min tavg and upsampled. That
# halves an 11 GB download to one.
URL_TMIN_30S = BASE + "wc2.1_30s_tmin.zip"
SUB30 = 5                      # 30 arc-sec cells per 2.5 arc-min cell
BAND_ROWS = 2160               # rows of the 30s grid processed at a time
PROBE_R = 5                    # 30s cells to search for land around a site

THRESHOLDS = {"L1": 1.2, "L2": 15.0, "L3": 17.8, "WQN": 16.35,
              "WQ0": 20.0, "WREL": 0.10,
              # Cool-season leaf wetness. Bud rot needs the crown to stay wet
              # at cool temperatures, so the gate is conjunctive: a cold
              # quarter is survivable if it is dry, and a wet quarter if it is
              # warm. Neither half works alone -- winter VPD alone would
              # exclude Lima (0.68 kPa) and Funchal (0.77), and winter rain
              # alone would exclude Medellin (277 mm) and Cali (188), all four
              # real coconut sites. Together they remove Taipei, Keelung and
              # Yilan from the sites the other criteria admit (Perth is cool
              # and wet too but already fails the coldest month). Not a fitted
              # pair: every CQT in 16.8-18.6 with every CQP in 126-177 gives the
              # same verdict on every check site, scored on the gate inputs
              # this build logs; Yilan (16.7 C), Yonaguni (18.6 C), Bermuda
              # (126 mm) and Taipei (178 mm) bound that box, and the pair
              # below sits inside it.
              "CQT": 17.7, "CQP": 135.0}
NO_CONSTRAINT = 99.0
WET_NODATA = -32768            # wet plane value for a cell with no WorldClim land
SIMPLIFY_TOL = 0.006           # deg; half a fine cell
MIN_RING = 3                   # a triangle is the smallest real ring; v11 keeps these

SITES = [("Medellin", 6.24, -75.58), ("Cali", 3.44, -76.52),
         ("Palmira", 3.54, -76.30), ("Bogota", 4.71, -74.07),
         ("Nairobi", -1.29, 36.82), ("Baguio", 16.41, 120.59),
         ("Tenerife", 28.4682, -16.2546), ("Shantou", 23.35, 116.68),
         ("Taipei", 25.03, 121.57), ("Funchal", 32.65, -16.91),
         ("Saint Helena", -15.955, -5.718), ("Ascension", -7.93, -14.42),
         ("Brasilia", -15.79, -47.88), ("Mexico City", 19.43, -99.13)]


def fetch_months(kind):
    """Yield (month_index, array) as int16 tenths of degC, -32768 for nodata."""
    url = URLS[kind]
    print(f"downloading {kind}: {url}", flush=True)
    req = urllib.request.Request(url, headers={"User-Agent": "anglil.github.io/coconut"})
    with urllib.request.urlopen(req, timeout=1800) as r:
        blob = r.read()
    print(f"  {len(blob)/1e6:.0f} MB", flush=True)
    import rasterio
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        names = z.namelist()
        for mo in range(12):
            name = next(n for n in names if n.endswith(f"_{mo+1:02d}.tif"))
            with rasterio.open(io.BytesIO(z.read(name))) as src:
                a = src.read(1)
                nod = src.nodata
            assert a.shape == (H, W), (a.shape, (H, W))
            bad = ~np.isfinite(a) if nod is None else (~np.isfinite(a)) | (a == nod)
            out = np.where(bad, -32768, np.rint(a*10.0)).astype(np.int16)
            del a, bad
            yield mo, out


def warmest_quarter():
    """Returns (wqn tenths int16, land mask bool) on the fine grid.

    Streams the months rather than stacking them: at 2.5 arc-min a single
    float32 plane is 149 MB and the naive 12-deep stacks used at 10 arc-min
    would need several GB.
    """
    tavg = np.empty((12, H, W), dtype=np.int16)
    for mo, a in fetch_months("tavg"):
        tavg[mo] = a
        print(f"  tavg {mo+1:02d} read", flush=True)
    land = tavg[0] != -32768
    print(f"  land cells {int(land.sum()):,} of {H*W:,} ({land.mean()*100:.1f}%)", flush=True)

    best = np.full((H, W), -(1 << 30), dtype=np.int32)
    start = np.zeros((H, W), dtype=np.int8)
    worst = np.full((H, W), (1 << 30), dtype=np.int32)
    cstart = np.zeros((H, W), dtype=np.int8)
    for i in range(12):
        s = (tavg[i].astype(np.int32) + tavg[(i+1) % 12] + tavg[(i+2) % 12])
        better = s > best
        best = np.where(better, s, best)
        start = np.where(better, np.int8(i), start)
        colder = s < worst
        worst = np.where(colder, s, worst)
        cstart = np.where(colder, np.int8(i), cstart)
        del s, better, colder
    del tavg, best
    cq_tavg = (worst/3.0/10.0).astype(np.float32)
    del worst
    print("  warmest quarter chosen", flush=True)

    acc = np.zeros((H, W), dtype=np.int32)
    cnt = np.zeros((H, W), dtype=np.int8)
    for mo, a in fetch_months("tmin"):
        inq = (start == mo) | (start == (mo-1) % 12) | (start == (mo-2) % 12)
        acc += np.where(inq, a.astype(np.int32), 0)
        cnt += inq
        del a, inq
        print(f"  tmin {mo+1:02d} folded", flush=True)
    assert int(cnt[land].min()) == 3, int(cnt[land].min())
    wqn = np.where(land, acc//3, 0).astype(np.int16)
    del acc, cnt

    pacc = np.zeros((H, W), dtype=np.int32)
    pcnt = np.zeros((H, W), dtype=np.int8)
    for mo, a in fetch_months("prec"):
        inq = (cstart == mo) | (cstart == (mo-1) % 12) | (cstart == (mo-2) % 12)
        pacc += np.where(inq, np.maximum(a.astype(np.int32), 0), 0)
        pcnt += inq
        del a, inq
        print(f"  prec {mo+1:02d} folded", flush=True)
    cq_prec = (pacc/3.0/10.0).astype(np.float32)   # fetch_months scaled by 10
    del pacc, pcnt, cstart
    print(f"  coldest-quarter tavg {np.nanmin(cq_tavg[land]):.1f}..{np.nanmax(cq_tavg[land]):.1f} C, "
          f"prec {np.nanmin(cq_prec[land]):.0f}..{np.nanmax(cq_prec[land]):.0f} mm/month", flush=True)
    return wqn, land, start, cq_tavg, cq_prec


def encode_plane(plane):
    v = np.rint(plane).astype(np.int64)
    res = v.copy()
    res[1:, :] -= v[:-1, :]
    res[:, 1:] -= v[:, :-1]
    res[1:, 1:] += v[:-1, :-1]
    flat = res.ravel()
    zz = (flat << 1) ^ (flat >> 63)
    out = bytearray()
    for n in zz.tolist():
        while True:
            b = n & 127
            n >>= 7
            out.append(b | 128 if n else b)
            if not n:
                break
    return bytes(out)


def coastline_land(sub=FINE):
    """Land mask from the shipped 10 m coastline, at `sub` cells per degree.

    WorldClim is the climate source but not a reliable land inventory at
    this scale: Saint Helena, 122 km2, is absent from its grid entirely --
    no land within 1,269 km of it -- while Ascension and Bermuda are
    present. An island WorldClim has never heard of should still be judged
    on the three reanalysis criteria rather than vanishing from the map.

    Rasterise the coastline as barriers and flood-fill from open ocean;
    whatever the fill cannot reach is land. Point-in-polygon does not work
    on that layer: only islands are closed rings, continents are open lines.
    """
    from scipy import ndimage
    b64 = "".join(open(os.path.join(SUNSHINE, f"coastline10.b64.part{i}")).read()
                  for i in (0, 1))
    buf = np.frombuffer(gzip.decompress(base64.b64decode(b64)), dtype=np.uint8)
    pos = 0

    def uvar():
        nonlocal pos
        v = 0; sh = 0
        while True:
            x = int(buf[pos]); pos += 1
            v |= (x & 0x7F) << sh
            if not (x & 0x80):
                return v
            sh += 7

    def svar():
        v = uvar()
        return (v >> 1) ^ (-(v & 1))

    res = 1.0/sub
    rows, cols = int(180*sub), int(360*sub)
    bar = np.zeros((rows, cols), dtype=bool)
    for _ in range(uvar()):
        n = uvar()
        x = svar(); y = svar()
        xs = [x]; ys = [y]
        for _ in range(n-1):
            x += svar(); y += svar()
            xs.append(x); ys.append(y)
        xs = np.array(xs)/100000.0; ys = np.array(ys)/100000.0
        dx = np.diff(xs); dy = np.diff(ys)
        steps = np.maximum(1, (np.hypot(dx, dy)/(res*0.5)).astype(int))
        for i in range(len(dx)):
            t = np.linspace(0, 1, steps[i]+1)
            r = ((90.0-(ys[i]+dy[i]*t))/res).astype(int)
            c = (((xs[i]+dx[i]*t)+180.0)/res).astype(int)
            ok = (r >= 0) & (r < rows) & (c >= 0) & (c < cols)
            bar[r[ok], c[ok]] = True
    lab, _ = ndimage.label(~bar)
    sea = lab[int((90.0+30.0)/res), int((-140.0+180.0)/res)]
    water = lab == sea
    for la in range(-80, 81, 2):          # the fill cannot cross the seam
        r = int((90.0-la)/res)
        a, b = lab[r, 0], lab[r, cols-1]
        if a and b and a != b and (water[r, 0] or water[r, cols-1]):
            water |= (lab == a) | (lab == b)
    return ~water


def agg_frac(prefix, sub, h30, w30, want_frac=True, bandrows=4320):
    """Pass fraction per sub x sub block of the raw 30 arc-sec decision.

    Streamed in bands: at sub=1 the field is 933M cells and a float32 copy
    would be 3.7 GB, so the global counts come back without materialising it.
    """
    ho, wo = h30//sub, w30//sub
    vb = np.memmap(prefix+".vb", dtype=np.uint8, mode="r", shape=(h30, w30))
    ln = np.memmap(prefix+".ln", dtype=np.uint8, mode="r", shape=(h30, w30))
    pct = np.zeros((ho, wo), dtype=np.uint8) if want_frac else None
    isl = np.zeros((ho, wo), dtype=bool) if want_frac else None
    n_in = n_part = n_land = 0
    # at sub=1 a band's float temporaries are 8x its uint8 bytes, so keep
    # the band small enough that the peak stays well inside the runner
    if sub == 1:
        bandrows = min(bandrows, 1080)
    step = max(sub, (bandrows//sub)*sub)
    for r0 in range(0, h30, step):
        nr = min(step, h30-r0) // sub * sub
        if nr <= 0:
            break
        a = vb[r0:r0+nr].reshape(nr//sub, sub, wo, sub).sum(axis=(1, 3), dtype=np.int32)
        b = ln[r0:r0+nr].reshape(nr//sub, sub, wo, sub).sum(axis=(1, 3), dtype=np.int32)
        f = np.where(b > 0, a/np.maximum(b, 1), 0.0)
        n_in += int(((f >= 0.5) & (b > 0)).sum())
        n_part += int(((f > 0) & (f < 1) & (b > 0)).sum())
        n_land += int((b > 0).sum())
        if want_frac:
            pct[r0//sub:r0//sub+nr//sub] = np.rint(f*100.0).astype(np.uint8)
            isl[r0//sub:r0//sub+nr//sub] = b > 0
    del vb, ln
    return pct, isl, {"viable": n_in, "partly": n_part, "land": n_land}


def site_cell_verdicts(prefix, sub, h30, w30, sites):
    """Would the drawn line enclose each site, if contoured at this cell size?

    The published score is a POINT verdict at 30 arc-sec; the line is a
    threshold on a cell's pass fraction. Those are different questions and
    they disagreed at Medellin, so score the second one directly.
    """
    vb = np.memmap(prefix+".vb", dtype=np.uint8, mode="r", shape=(h30, w30))
    ln = np.memmap(prefix+".ln", dtype=np.uint8, mode="r", shape=(h30, w30))
    out = {}
    for nm, la, lo in sites:
        r = min(h30-1, max(0, int((90.0-la)*120.0)))
        c = min(w30-1, max(0, int((lo+180.0)*120.0)))
        r0, c0 = (r//sub)*sub, (c//sub)*sub
        a = int(vb[r0:r0+sub, c0:c0+sub].sum())
        b = int(ln[r0:r0+sub, c0:c0+sub].sum())
        f = (a/b) if b else 0.0
        out[nm] = {"frac": round(f, 3), "in": bool(b and f >= 0.5)}
    del vb, ln
    return out


def refine_wqn_30s(start_25, land_25, probes=None, gate_25=None, coast_25=None,
                   fine_prefix=None):
    """Warmest-quarter night minimum on the 30 arc-sec grid, banded.

    Returns (viable_count, land_count) summed into 2.5 arc-min cells, so the
    caller never holds a 933M-cell plane. The quarter index comes from the
    2.5 arc-min tavg and is repeated into each 30s cell.

    probes maps a name to (lat, lon); each is sampled at its own 30 arc-sec
    cell as the band holding it goes past. A site is a point, so its verdict
    belongs at point resolution -- the surrounding cell's pass fraction
    answers a different question and, for a valley town, a colder one.
    """
    import rasterio
    H30, W30 = H*SUB30, W*SUB30
    # Keeping the raw 30s decision on disk lets the caller re-aggregate it to
    # any cell size afterwards. Holding it in RAM is 933M cells; as two uint8
    # memmaps it is 1.9 GB of scratch and costs nothing at peak.
    vb_mm = ln_mm = None
    if fine_prefix:
        vb_mm = np.memmap(fine_prefix+".vb", dtype=np.uint8, mode="w+", shape=(H30, W30))
        ln_mm = np.memmap(fine_prefix+".ln", dtype=np.uint8, mode="w+", shape=(H30, W30))
    path = "/tmp/wc_tmin_30s.zip"
    if not os.path.exists(path):
        print(f"downloading 30s tmin: {URL_TMIN_30S}", flush=True)
        req = urllib.request.Request(URL_TMIN_30S,
                                     headers={"User-Agent": "anglil.github.io/coconut"})
        with urllib.request.urlopen(req, timeout=3600) as r, open(path, "wb") as f:
            n = 0
            while True:
                chunk = r.read(1 << 24)
                if not chunk:
                    break
                f.write(chunk); n += len(chunk)
                if n % (1 << 30) < (1 << 24):
                    print(f"  {n/1e9:.1f} GB", flush=True)
        print(f"  {os.path.getsize(path)/1e9:.1f} GB on disk", flush=True)

    zf = zipfile.ZipFile(path)
    members = []
    for mo in range(12):
        members.append(next(n for n in zf.namelist() if n.endswith(f"_{mo+1:02d}.tif")))
    # extract once; rasterio needs random access and the zip members are
    # deflated, so a windowed read straight from the archive would inflate
    # the whole member for every band.
    tifs = []
    for mo, nm in enumerate(members):
        dst = f"/tmp/tmin30_{mo:02d}.tif"
        if not os.path.exists(dst):
            with zf.open(nm) as src, open(dst, "wb") as out:
                while True:
                    c = src.read(1 << 24)
                    if not c:
                        break
                    out.write(c)
        tifs.append(dst)
    zf.close()
    os.remove(path)
    print(f"  extracted 12 months, {sum(os.path.getsize(t) for t in tifs)/1e9:.1f} GB",
          flush=True)

    probe_rc = {}
    for nm, (la, lo) in (probes or {}).items():
        probe_rc[nm] = (int((90.0-la)*60*60/30), int((lo+180.0)*60*60/30))
    probe_out = {}
    # Nearest cell WITH WorldClim data, for the reported night minimum only.
    # A coastal site often snaps to a coastline-only land cell (Miami,
    # Bermuda, Florianopolis, Vila do Porto), where the verdict is decided on
    # the three ERA5 terms and there is no night minimum to report, though
    # the source has one a cell or two inland. The verdict stays the snapped
    # cell's; this only fills wqn30 so the field means the same at every site.
    wc_probe = {}
    srcs = [rasterio.open(t) for t in tifs]
    assert srcs[0].height == H30 and srcs[0].width == W30, (srcs[0].shape, (H30, W30))
    vcount = np.zeros((H, W), dtype=np.int16)
    lcount = np.zeros((H, W), dtype=np.int16)
    planes = load_planes(os.path.join(SUNSHINE, "coconut_temp_025_v3.b64"), 4)
    for r0 in range(0, H30, BAND_ROWS):
        nr = min(BAND_ROWS, H30-r0)
        win = rasterio.windows.Window(0, r0, W30, nr)
        acc = np.zeros((nr, W30), dtype=np.int32)
        cnt = np.zeros((nr, W30), dtype=np.int8)
        q = np.repeat(np.repeat(start_25[r0//SUB30:(r0+nr)//SUB30], SUB30, 0),
                      SUB30, 1)[:nr]
        bad = None
        for mo, src in enumerate(srcs):
            a = src.read(1, window=win)
            m = (~np.isfinite(a)) if src.nodata is None else \
                ((~np.isfinite(a)) | (a == src.nodata))
            bad = m if bad is None else (bad | m)
            t = np.where(m, 0, np.rint(a*10.0)).astype(np.int32)
            inq = (q == mo) | (q == (mo-1) % 12) | (q == (mo-2) % 12)
            acc += np.where(inq, t, 0); cnt += inq
            del a, m, t, inq
        ln = ~bad                      # WorldClim validity: where wqn exists
        lnf = ln                       # land for counting: union with coastline
        if coast_25 is not None:
            cg = np.repeat(np.repeat(coast_25[r0//SUB30:(r0+nr)//SUB30], SUB30, 0),
                           SUB30, 1)[:nr]
            lnf = ln | cg
            del cg
        wqn = np.where(cnt > 0, acc/np.maximum(cnt, 1), 0)/10.0
        del acc, cnt, bad
        # ERA5 terms, block-repeated from 0.25 deg into this band
        rr = (np.arange(r0, r0+nr)//(SUB30*K))
        era = [np.repeat(p[rr][:, np.arange(W30)//(SUB30*K)], 1, 0) for p in planes[:3]]
        floor = THRESHOLDS["L2"] - THRESHOLDS["WREL"]*np.maximum(
            0.0, wqn - THRESHOLDS["WQ0"])*ln
        Sb = np.minimum.reduce([
            era[0]-THRESHOLDS["L1"], era[1]-floor, era[2]-THRESHOLDS["L3"],
            np.where(ln, wqn-THRESHOLDS["WQN"], NO_CONSTRAINT)])
        wqn_keep = wqn
        del era, floor
        # Gate BEFORE the verdict and before the probes read Sb. Applying it
        # afterwards is a silent no-op: vb is already fixed, so the gate
        # changes nothing on the map and nothing in the scorecard.
        if gate_25 is not None:
            g = np.repeat(np.repeat(gate_25[r0//SUB30:(r0+nr)//SUB30], SUB30, 0),
                          SUB30, 1)[:nr]
            Sb = np.where(g, np.minimum(Sb, -0.5), Sb)
            del g
        vb = (Sb >= 0) & lnf

        # A coastal or island site's exact 30 arc-sec cell is often water --
        # Miami, Bermuda and Florianopolis all landed on one -- and WorldClim
        # has no night minimum there, so a bare point sample reads them as
        # not-land and marks them excluded while their whole cell passes.
        # Snap to the nearest land cell within PROBE_R (about 5 km), keeping
        # the closest candidate seen across bands so a window split at a band
        # edge still resolves.
        for nm, (pr, pc) in probe_rc.items():
            rlo, rhi = max(pr-PROBE_R, r0), min(pr+PROBE_R, r0+nr-1)
            if rhi < rlo:
                continue
            clo, chi = max(pc-PROBE_R, 0), min(pc+PROBE_R, W30-1)
            subw = ln[rlo-r0:rhi-r0+1, clo:chi+1]
            if subw.any():
                rw, cw = np.nonzero(subw)
                d2w = (rw+rlo-pr)**2 + (cw+clo-pc)**2
                kw = int(np.argmin(d2w))
                bw = wc_probe.get(nm)
                if bw is None or int(d2w[kw]) < bw[0]:
                    wc_probe[nm] = (int(d2w[kw]),
                                    round(float(wqn_keep[rw[kw]+rlo-r0, cw[kw]+clo]), 4))
            sub = lnf[rlo-r0:rhi-r0+1, clo:chi+1]
            if not sub.any():
                continue
            rr_i, cc_i = np.nonzero(sub)
            d2 = (rr_i+rlo-pr)**2 + (cc_i+clo-pc)**2
            k = int(np.argmin(d2))
            best = probe_out.get(nm)
            if best is not None and best["dist2"] <= int(d2[k]):
                continue
            br, bc = rr_i[k]+rlo-r0, cc_i[k]+clo
            has_wc = bool(ln[br, bc])
            # Four decimals, not one. The WQn margins quoted in the write-up
            # are differences against 16.35, so a value rounded to a tenth
            # quantises every margin to 0.05: Medellin's +0.0833 was reported
            # as +0.05 and Swakopmund's -0.0167 as -0.05. The verdict never
            # used the rounded value, but anything reading this field did.
            probe_out[nm] = {"wqn30": round(float(wqn_keep[br, bc]), 4) if has_wc else None,
                             "S30": round(float(Sb[br, bc]), 2),
                             "land": True, "worldclim": has_wc, "dist2": int(d2[k]),
                             "snapped_km": round(float(np.sqrt(d2[k]))*0.927, 1)}
        del Sb
        if vb_mm is not None:
            vb_mm[r0:r0+nr] = vb.astype(np.uint8)
            ln_mm[r0:r0+nr] = lnf.astype(np.uint8)
        rows25 = nr//SUB30
        vcount[r0//SUB30:r0//SUB30+rows25] += \
            vb.reshape(rows25, SUB30, W, SUB30).sum(axis=(1, 3)).astype(np.int16)
        lcount[r0//SUB30:r0//SUB30+rows25] += \
            lnf.reshape(rows25, SUB30, W, SUB30).sum(axis=(1, 3)).astype(np.int16)
        del vb, ln, lnf, wqn, wqn_keep
        print(f"  band {r0//BAND_ROWS+1}/{-(-H30//BAND_ROWS)} done", flush=True)
    for src in srcs:
        src.close()
    for t in tifs:
        os.remove(t)
    if vb_mm is not None:
        vb_mm.flush(); ln_mm.flush()
        del vb_mm, ln_mm
    for nm, rec in probe_out.items():
        if rec["wqn30"] is None and nm in wc_probe:
            rec["wqn30"] = wc_probe[nm][1]
            rec["wqn30_from_km"] = round(float(np.sqrt(wc_probe[nm][0]))*0.927, 1)
    return vcount, lcount, probe_out


def main():
    global FINE, H, W, K
    selftest = "--selftest" in sys.argv
    if selftest:
        # Exercise contour/simplify/fraction/encode without the 1.5 GB
        # download, by running the fine path at the coarse grid using the
        # shipped planes. Output must land close to the current boundary.
        from build_coconut_boundary import load_scaled
        FINE, H, W, K = 4, ROWS, COLS, 1
        bio = load_scaled(os.path.join(SUNSHINE, "coconut_bio_025_v3.b64"), 3, 1.0)
        wqn = (bio[2]/10.0).astype(np.float32)
        land = bio[1] > 0.5
        cq_tavg = cq_prec = None
        wc_land = land
        print(f"selftest: {H}x{W} grid, land {int(land.sum()):,}", flush=True)
    else:
        wqn_t, wc_land, start_25, cq_tavg, cq_prec = warmest_quarter()
        wqn = wqn_t.astype(np.float32)/10.0
        del wqn_t
        coast = coastline_land()
        extra = coast & ~wc_land
        land = wc_land | coast
        print(f"  coastline adds {int(extra.sum()):,} land cells WorldClim lacks "
              f"({extra.sum()/max(int(land.sum()), 1)*100:.2f}% of land); on those "
              f"the night minimum cannot be evaluated and does not apply",
              flush=True)

    planes = load_planes(os.path.join(SUNSHINE, "coconut_temp_025_v3.b64"), 4)
    print("ERA5 planes loaded; block-repeating to the fine grid", flush=True)
    l1, l2, l3 = (np.repeat(np.repeat(p, K, 0), K, 1) for p in planes[:3])
    del planes

    floor = THRESHOLDS["L2"] - THRESHOLDS["WREL"]*np.maximum(
        0.0, wqn - THRESHOLDS["WQ0"])*(wc_land if not selftest else land)
    S = np.minimum.reduce([
        l1 - THRESHOLDS["L1"],
        l2 - floor,
        l3 - THRESHOLDS["L3"],
        # keyed on WorldClim validity, not the union: where only the
        # coastline says land there is no night minimum to test against
        np.where(wc_land if not selftest else land,
                 wqn - THRESHOLDS["WQN"], NO_CONSTRAINT),
    ]).astype(np.float32)
    del l1, l2, l3, floor
    # cool-season leaf-wetness gate (conjunctive; see THRESHOLDS)
    gate = None
    if cq_tavg is not None:
        gate = ((cq_tavg < THRESHOLDS["CQT"]) & (cq_prec > THRESHOLDS["CQP"])
                & wc_land)
        print(f"  cool-wet gate removes {int(gate.sum()):,} land cells "
              f"({gate.sum()/max(int(land.sum()), 1)*100:.2f}% of land)", flush=True)
        S = np.where(gate, np.minimum(S, -0.5), S).astype(np.float32)
    viable = S >= 0
    print(f"  fine viable cells {int(viable.sum()):,}; "
          f"viable land {int((viable & land).sum()):,}", flush=True)

    frac25 = None
    probe30 = {}
    if not selftest and "--arcsec30" in sys.argv:
        # Decide on the 30 arc-sec grid instead, and carry the answer up as
        # the share of each 2.5 arc-min cell that passes. Medellin's cell
        # already reaches 16.40 at its warmest 2.5 arc-min subcell against a
        # 16.35 floor, so the Aburra valley is only just unresolved here.
        from check_sites import COCONUT as _CO, NON_COCONUT as _NC
        probes = {n: (la, lo) for n, la, lo in list(_CO)+list(_NC)+SITES}
        fine_prefix = "/tmp/coconut30" if "--compare-contours" in sys.argv else None
        vcount, lcount, probe30 = refine_wqn_30s(start_25, land, probes, gate,
                                                 coast_25=coast,
                                                 fine_prefix=fine_prefix)
        frac25 = np.where(lcount > 0, vcount/np.maximum(lcount, 1), 0.0)
        land = lcount > 0
        viable = frac25 >= 0.5
        S = (frac25 - 0.5).astype(np.float32)   # contour this at zero
        print(f"  30s decision: viable 2.5-min cells {int((viable & land).sum()):,}; "
              f"partly-passing cells "
              f"{int(((frac25 > 0) & (frac25 < 1) & land).sum()):,}", flush=True)

        if fine_prefix:
            # The published 90/91 is a POINT verdict at 30 arc-sec; the line
            # is drawn where half of a CELL's land passes. Medellin clears
            # the first and fails the second, so compare cell sizes on the
            # question the line actually asks, before redrawing anything.
            from check_sites import COCONUT as _C2, NON_COCONUT as _N2
            truth = [(n, la, lo, True) for n, la, lo in _C2] + \
                    [(n, la, lo, False) for n, la, lo in _N2]
            H30, W30 = H*SUB30, W*SUB30
            print("\n  contour cell size comparison "
                  "(line verdict = half the cell's land passes)")
            print(f"  {'cell':>8} {'viable cells':>13} {'partly':>9} "
                  f"{'line score':>11}  {'Medellin':>9} {'Baguio':>8}")
            for sub, label in ((5, "2.5 min"), (2, "1 min"), (1, "30 sec")):
                v = site_cell_verdicts(fine_prefix, sub, H30, W30,
                                       [(n, la, lo) for n, la, lo, _ in truth])
                good = sum(1 for n, _, _, w in truth if v[n]["in"] == w)
                _, _, st = agg_frac(fine_prefix, sub, H30, W30, want_frac=False)
                print(f"  {label:>8} {st['viable']:13,} {st['partly']:9,} "
                      f"{good:7d}/{len(truth):<3d}  "
                      f"{v['Medellin']['frac']:9.2f} {v['Baguio']['frac']:8.2f}",
                      flush=True)
                wrong = [n for n, _, _, w in truth if v[n]["in"] != w]
                print(f"           misses: {sorted(wrong)}", flush=True)

    if cq_tavg is not None:
        # Every check site, not only the hand-picked SITES, so the gate's
        # robustness claim (THRESHOLDS) can be re-scored from this log. A
        # coastal site whose own 2.5 arc-min cell is sea reads the nearest
        # WorldClim land cell within two cells instead of the sea's nodata.
        from check_sites import COCONUT as _GC, NON_COCONUT as _GN
        seen, gsites = set(), []
        for nm, la, lo in list(_GC)+list(_GN)+SITES:
            if nm not in seen:
                seen.add(nm); gsites.append((nm, la, lo))
        print("\n  cool-wet gate inputs (coldest quarter, nearest WorldClim land cell):")
        print(f"  {'site':22s} {'tavg':>7} {'prec mm':>9} {'cool':>6} {'wet':>5} {'gated':>6}")
        for nm, la, lo in gsites:
            r = int((90.0-la)*FINE); c = int((lo+180.0)*FINE)
            best = None
            for dr in range(-2, 3):
                for dc in range(-2, 3):
                    rr_, cc_ = r+dr, (c+dc) % W
                    if 0 <= rr_ < H and wc_land[rr_, cc_]:
                        d = dr*dr+dc*dc
                        if best is None or d < best[0]:
                            best = (d, rr_, cc_)
            if best is None:
                print(f"  {nm:22s} {'n/a':>7} {'n/a':>9}   (no WorldClim land within 2 cells)",
                      flush=True)
                continue
            _, r, c = best
            t, pr = float(cq_tavg[r, c]), float(cq_prec[r, c])
            print(f"  {nm:22s} {t:7.1f} {pr:9.0f} "
                  f"{str(t < THRESHOLDS['CQT']):>6} {str(pr > THRESHOLDS['CQP']):>5} "
                  f"{str(bool(gate[r, c])):>6}", flush=True)
    print("\n  site           fine WQn   fine S   verdict")
    for nm, la, lo in SITES:
        r = int((90.0-la)*FINE); c = int((lo+180.0)*FINE)
        print(f"  {nm:14s} {wqn[r, c]:8.1f} {S[r, c]:+8.2f}   "
              f"{'IN' if viable[r, c] and land[r, c] else 'out'}", flush=True)

    # How much headroom is left in the terrain? For a site that misses, the
    # spread of the fine field inside its 0.25 deg cell says whether a finer
    # source would cross the floor or whether the valley genuinely reads
    # cool. Reported before the scoring so a failed build still shows it.
    print("\n  within the enclosing 0.25 deg cell, warmest-quarter night minimum:")
    print(f"  {'site':14s} {'at site':>8} {'cell max':>9} {'90th pct':>9} {'pass frac':>10}")
    for nm, la, lo in SITES:
        r = int((90.0-la)*FINE); c = int((lo+180.0)*FINE)
        r0, c0 = (r//K)*K, (c//K)*K
        blk = wqn[r0:r0+K, c0:c0+K]
        lb = land[r0:r0+K, c0:c0+K]
        vb = viable[r0:r0+K, c0:c0+K] & lb
        if not lb.any():
            continue
        print(f"  {nm:14s} {wqn[r, c]:8.1f} {blk[lb].max():9.1f} "
              f"{np.percentile(blk[lb], 90):9.1f} "
              f"{vb.sum()/max(int(lb.sum()), 1)*100:9.0f}%", flush=True)

    # Score the full check list here and commit the result. The fine WQn is
    # far too large to ship, so this is the only place the fine rule can be
    # scored; check_sites.py reads this file rather than re-deriving a
    # verdict the shipped planes can no longer reproduce.
    from check_sites import COCONUT, NON_COCONUT
    scored, misses = {}, []
    for want, group in ((True, COCONUT), (False, NON_COCONUT)):
        for nm, la, lo in group:
            r = int((90.0-la)*FINE); c = int((lo+180.0)*FINE)
            p = probe30.get(nm)
            if p is not None:
                # Point verdict at 30 arc-sec. The enclosing cell's pass
                # fraction is deliberately NOT stored: it duplicates
                # coconut_frac_025_v1, which is what the page shades, and the
                # copy silently went stale -- ten sites drifted by up to 0.69,
                # Cali holding 1.00 against 0.31 in the layer, and a paragraph
                # of the write-up was written off the wrong one. Read the
                # layer; see check_sites.pass_fraction().
                got = bool(p["S30"] >= 0 and p["land"])
                scored[nm] = {"lat": la, "lon": lo, "expected": want, "got": got,
                              "wqn30": p["wqn30"], "S30": p["S30"]}
                if "wqn30_from_km" in p:
                    # night minimum read inland of a coastline-only cell;
                    # the verdict (S30) is still the snapped cell's
                    scored[nm]["wqn30_from_km"] = p["wqn30_from_km"]
            else:
                got = bool(viable[r, c] and land[r, c])
                scored[nm] = {"lat": la, "lon": lo, "expected": want, "got": got,
                              "wqn": round(float(wqn[r, c]), 1),
                              "S": round(float(S[r, c]), 2)}
            if got != want:
                misses.append(nm)
    n_co = sum(1 for n, _, _ in COCONUT if scored[n]["got"])
    n_nc = sum(1 for n, _, _ in NON_COCONUT if not scored[n]["got"])
    total = len(COCONUT)+len(NON_COCONUT)
    summary = {"grid": f"{FINE} per degree", "coconut_kept": n_co,
               "coconut_total": len(COCONUT), "non_coconut_excluded": n_nc,
               "non_coconut_total": len(NON_COCONUT),
               "correct": n_co+n_nc, "total": total, "misses": sorted(misses)}
    outs = os.path.join(SUNSHINE, "coconut_fine_sites.json")
    if not selftest:
        with open(outs, "w") as f:
            json.dump({"summary": summary, "sites": scored}, f, indent=1, sort_keys=True)
    print(f"\n  fine-grid score {n_co+n_nc}/{total} "
          f"(coconut {n_co}/{len(COCONUT)}, non-coconut {n_nc}/{len(NON_COCONUT)})")
    print(f"  misses: {sorted(misses)}", flush=True)

    # fraction of each 0.25 deg cell's land that passes; over water, the
    # cell is uniform because ERA5 is constant across it and wqn does not
    # apply, so this is 0 or 100 there.
    vb = viable.reshape(ROWS, K, COLS, K)
    lb = land.reshape(ROWS, K, COLS, K)
    land_n = lb.sum(axis=(1, 3))
    frac = np.where(land_n > 0,
                    (vb & lb).sum(axis=(1, 3))/np.maximum(land_n, 1),
                    vb.mean(axis=(1, 3)))
    pct = np.clip(np.rint(frac*100.0), 0, 100)
    out = ("/tmp/coconut_frac_selftest.b64" if selftest
           else os.path.join(SUNSHINE, "coconut_frac_025_v1.b64"))
    with open(out, "w") as f:
        f.write(base64.b64encode(gzip.compress(encode_plane(pct), 9)).decode())
    print(f"\n  wrote {out} ({os.path.getsize(out)/1e3:.0f} kB); "
          f"cells fully viable {int((pct == 100).sum()):,}, "
          f"partly {int(((pct > 0) & (pct < 100)).sum()):,}", flush=True)

    # Ship the gate's own fields at 0.25 deg so the page can show why a cell
    # is gated. Without them the hover would have to recompute a rule it has
    # no inputs for, and would disagree with the line.
    if cq_tavg is not None:
        # Means over each cell's WorldClim LAND only. Ocean subcells carry
        # nodata, which warmest_quarter() turns into -3276.8 C for the
        # temperature and clamps to 0 for the rain, so a plain mean over all
        # 36 subcells drove coastal cells to -1,700 C (Funchal) and diluted
        # their rain. A cell with no WorldClim land gets WET_NODATA, which
        # the page shows as n/a. The gate itself never read these planes.
        wl = wc_land.reshape(ROWS, K, COLS, K)
        nl = wl.sum(axis=(1, 3))
        has = nl > 0

        def land_mean(a):
            s = np.where(wl, a.reshape(ROWS, K, COLS, K), 0.0).sum(axis=(1, 3),
                                                                   dtype=np.float64)
            return s/np.maximum(nl, 1)
        cqt25, cqp25 = land_mean(cq_tavg), land_mean(cq_prec)
        outw = os.path.join(SUNSHINE, "coconut_wet_025_v1.b64")
        blobw = gzip.compress(
            encode_plane(np.where(has, np.rint(cqt25*10.0), WET_NODATA)) +
            encode_plane(np.where(has, np.rint(cqp25), WET_NODATA)), 9)
        print(f"  wet planes: {int(has.sum()):,} cells with WorldClim land; coldest-quarter "
              f"tavg {cqt25[has].min():.1f}..{cqt25[has].max():.1f} C, prec "
              f"{cqp25[has].min():.0f}..{cqp25[has].max():.0f} mm/month", flush=True)
        with open(outw, "w") as f:
            f.write(base64.b64encode(blobw).decode())
        print(f"  wrote {outw} ({os.path.getsize(outw)/1e3:.0f} kB): "
              f"coldest-quarter tavg (tenths) and precipitation (mm/month)", flush=True)

        # Those two planes are a 0.25 deg MEAN, for display. They are not the
        # gate, and recomputing the gate from them gives a different answer:
        # Medellin's valley floor reads 20.4 C and is not gated, but its
        # 0.25 deg cell averages in the ridges around it, drops under 17.7,
        # and the page then cuts a city the line includes. The gate is decided
        # per 2.5 arc-min cell, so ship that decision as a bitmask -- it is
        # almost all zeros and costs little.
        outg = os.path.join(SUNSHINE, "coconut_gate_fine_v1.b64")
        bits = np.packbits(gate.astype(np.uint8).ravel())
        with open(outg, "w") as f:
            f.write(base64.b64encode(gzip.compress(bits.tobytes(), 9)).decode())
        print(f"  wrote {outg} ({os.path.getsize(outg)/1e3:.0f} kB): "
              f"{gate.shape[0]}x{gate.shape[1]} gate bitmask at {60/FINE:g} arc-min, "
              f"{int(gate.sum()):,} cells cut", flush=True)

    # Contour with the shipped builder's own functions, pointed at the fine
    # grid. Reimplementing them drifted twice: the antimeridian padding and
    # the cell-centre convention both have to match the ring classifier, and
    # a half-cell offset silently reclassifies every ring a cell or two
    # across. Reuse is the only way these stay in step.
    import build_coconut_boundary as B
    # The contour may be drawn on a finer cell than the 2.5 arc-min field the
    # rest of this function uses. Keep that field intact for the site scoring
    # and the 0.25 deg tint, and build a separate one here: the line asks
    # "does half this cell's land pass", and the answer depends on the cell.
    cS, cRES, cROWS, cCOLS = S, 1.0/FINE, H, W
    csub = 5
    for a in sys.argv:
        if a.startswith("--contour-sub="):
            csub = int(a.split("=", 1)[1])
    if csub != 5 and not selftest and "--arcsec30" in sys.argv:
        H30, W30 = H*SUB30, W*SUB30
        pct, isl, st = agg_frac("/tmp/coconut30", csub, H30, W30)
        cS = (pct.astype(np.float32)/100.0 - 0.5)
        cRES, cROWS, cCOLS = csub/120.0, H30//csub, W30//csub
        del pct, isl
        print(f"  contouring at {csub*30} arc-sec cells "
              f"({cROWS}x{cCOLS}); viable {st['viable']:,}, "
              f"partly {st['partly']:,}", flush=True)
    # The night minimum is refined to 30 arc-sec only when --arcsec30 ran; the
    # rule string has to say which, or it describes a grid the numbers did not
    # come from.
    wqn_grid = "30 arc-sec" if ("--arcsec30" in sys.argv and not selftest) \
        else f"{60/FINE:g} arc-min"
    B.RES, B.ROWS, B.COLS = cRES, cROWS, cCOLS
    lines = B.contours_lonlat(cS)
    print(f"  raw contours {len(lines)}, "
          f"{sum(len(x) for x in lines):,} vertices", flush=True)
    outer, pockets = B.split_rings(lines, cS)
    thin = lambda ls: [np.asarray(B.simplify(np.asarray(l, dtype=float), SIMPLIFY_TOL),
                                  dtype=float)
                       for l in ls if len(l) >= 2]
    outer, pockets = thin(outer), thin(pockets)
    def feat(name, ls):
        return {"type": "Feature", "properties": {"name": name},
                "geometry": {"type": "MultiLineString",
                             "coordinates": [[[round(float(x), 4), round(float(y), 4)]
                                              for x, y in a] for a in ls]}}
    # criteria go under properties, where the page and the drift guard read
    # them from; at the top level they are silently invisible to both.
    gj = {"type": "FeatureCollection",
          "properties": {
              "criteria": THRESHOLDS,
              # Report the grid the line was actually contoured on, not FINE.
              # With --contour-sub the two differ: v13 was cut at csub=2, one
              # arc-minute, while this field said "24 per degree" and sent a
              # reader looking for a 2.5 arc-min lattice that is not there.
              "grid": f"{round(1.0/cRES)} per degree",
              "simplify_tolerance_deg": SIMPLIFY_TOL,
              "rule": ("S = min(L1-1.2, L2-L2floor, L3-17.8, WQn-16.35; the last on land "
                       "only); L2floor = 15.0 - 0.10*max(0, WQn-20.0) on land, 15.0 over "
                       f"water; WQn on a {wqn_grid} grid, ERA5 terms block-repeated "
                       "from 0.25 deg; cool-wet gate: S capped at -0.5 where the "
                       "coldest quarter averages below 17.7 C and above 135 mm a "
                       "month, decided per 2.5 arc-min WorldClim land cell"),
              "note": ("the line is contoured on the fine grid; the page tints from "
                       "coconut_frac_025_v1, the share of each 0.25 deg cell's land "
                       "that passes, so tint and line come from the same field")},
          "features": [feat("boundary_S0", outer), feat("boundary_S0_pockets", pockets)]}
    blob = gzip.compress(json.dumps(gj, separators=(",", ":")).encode(), 9)
    # v13 is the shipped line, contoured on 1 arc-min cells. v12 was the
    # 2.5 arc-min contour and is gone: it scored 89/91 because Medellin's
    # cell was only 0.28 passing, and nothing loads it any more. Even a
    # coarser run writes here, so the page never loads a stale file that
    # some other run left behind.
    outb = ("/tmp/coconut_boundary_selftest.geojson.gz.b64" if selftest
            else os.path.join(SUNSHINE, "coconut_boundary_v13.geojson.gz.b64"))
    with open(outb, "w") as f:
        f.write(base64.b64encode(blob).decode())
    print(f"  wrote {outb} ({os.path.getsize(outb)/1e3:.0f} kB); "
          f"{len(outer)} outer + {len(pockets)} pockets, "
          f"{sum(len(a) for a in outer+pockets):,} vertices", flush=True)


if __name__ == "__main__":
    main()
