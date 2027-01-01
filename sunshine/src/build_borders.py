#!/usr/bin/env python3
"""Country borders for the World-view coconut layers, from Natural Earth
(public domain): admin-0 boundary lines on land.

Two tiers, built exactly like the two coastline tiers they are drawn with:

  borders50.b64  ne_50m_admin_0_boundary_lines_land, Douglas-Peucker at
                 0.02 deg and rounded to 0.001 deg, as coastline_global.geojson
                 (build_global_labels.py) is made from ne_50m_coastline; the page
                 draws it below zoom 6, where it draws that coastline.
  borders10.b64  ne_10m_admin_0_boundary_lines_land at 5e-5 deg, as
                 coastline10 (build_coastline10.py) is made from
                 ne_10m_coastline; drawn from zoom 6, with the 10m coastline.

Each line keeps its Natural Earth featurecla (international boundary,
disputed, line of control, indefinite ...) and a display tier. Natural
Earth's own min_zoom is 0 for 98% of these lines and its scalerank is 1 for
99%, so neither can stagger them; the tier is computed here instead, from the
size of the two countries a border separates, measured by each country's
total land-border length in the 10m data. A border takes the tier of the
smaller of its two countries:

  tier 1  both countries have at least 3000 km of land border
  tier 2  the smaller has 1000-3000 km
  tier 3  the smaller has under 1000 km (Luxembourg, Andorra, Qatar ...)

so the outlines of large countries come in first and small ones later, the
way the city labels come in by population. The page maps the tiers to zooms.
The 50m lines carry no country codes, so each takes the tier of the nearest
10m border (majority over its vertices). Lease and overlay limits
(Guantanamo, Baykonur ...) are not country borders and are left out.

Encoding (same varints as coastline10, little-endian base-128, zigzag for
signed): uvar nClasses, then per class uvar len + UTF-8 name; uvar nLines;
per line uvar nPoints, uvar class index, uvar tier, then svar x0, y0 and
svar deltas, in units of 1e-5 deg. gzip -9, base64.

Run: python3 src/build_borders.py   (downloads from naciscdn.org once)
"""
import base64, gzip, json, math, os, struct, urllib.request, zipfile
from collections import Counter

os.chdir(os.path.dirname(os.path.abspath(__file__)))
SRC = {
    '10m': ('https://naciscdn.org/naturalearth/10m/cultural/'
            'ne_10m_admin_0_boundary_lines_land.zip'),
    '50m': ('https://naciscdn.org/naturalearth/50m/cultural/'
            'ne_50m_admin_0_boundary_lines_land.zip'),
}
os.makedirs('global-src', exist_ok=True)


def fetch(scale):
    path = f'global-src/ne_{scale}_admin_0_boundary_lines_land.zip'
    if not os.path.exists(path):
        req = urllib.request.Request(SRC[scale], headers={'User-Agent': 'Mozilla/5.0'})
        with urllib.request.urlopen(req, timeout=120) as r, open(path, 'wb') as f:
            f.write(r.read())
    return path


def read_dbf(data):
    """Minimal dBASE III reader: list of dicts, fields stripped."""
    n = struct.unpack('<I', data[4:8])[0]
    hlen, rlen = struct.unpack('<HH', data[8:12])
    fields, pos = [], 32
    while data[pos] != 0x0D:
        name = data[pos:pos + 11].split(b'\0')[0].decode('ascii')
        ftype = chr(data[pos + 11])
        flen = data[pos + 16]
        fields.append((name, ftype, flen))
        pos += 32
    recs = []
    for i in range(n):
        r = data[hlen + i * rlen: hlen + (i + 1) * rlen]
        off, d = 1, {}
        for name, ftype, flen in fields:
            raw = r[off:off + flen]
            off += flen
            s = raw.decode('utf-8', 'replace').strip()
            if ftype in 'NF':
                try:
                    d[name] = float(s) if s else None
                except ValueError:
                    d[name] = None
            else:
                d[name] = s
        recs.append(d)
    return recs


def read_lines(zpath, base):
    """(points, attrs) per polyline part, attrs from the matching DBF row."""
    with zipfile.ZipFile(zpath) as z:
        shp = z.read(base + '.shp')
        dbf = read_dbf(z.read(base + '.dbf'))
    assert struct.unpack('<i', shp[32:36])[0] == 3, 'expected PolyLine shapes'
    out, pos, rec = [], 100, 0
    while pos < len(shp):
        _, clen = struct.unpack('>ii', shp[pos:pos + 8])
        body = shp[pos + 8:pos + 8 + clen * 2]
        pos += 8 + clen * 2
        stype = struct.unpack('<i', body[:4])[0]
        if stype == 3:
            nparts, npts = struct.unpack('<ii', body[36:44])
            parts = struct.unpack('<%di' % nparts, body[44:44 + 4 * nparts])
            off = 44 + 4 * nparts
            pts = struct.unpack('<%dd' % (2 * npts), body[off:off + 16 * npts])
            xy = [(pts[2 * i], pts[2 * i + 1]) for i in range(npts)]
            for k in range(nparts):
                seg = xy[parts[k]:parts[k + 1] if k + 1 < nparts else npts]
                if len(seg) >= 2:
                    out.append((seg, dbf[rec]))
        rec += 1
    assert rec == len(dbf), (rec, len(dbf))
    return out, list(dbf[0].keys()) if dbf else []


def simplify(pts, tol):
    """Iterative Douglas-Peucker in plain degrees: the same as
    build_coastline10.py's loop and as shapely's simplify, which made the two
    coastline tiers."""
    if len(pts) <= 2:
        return pts
    keep = bytearray(len(pts)); keep[0] = keep[-1] = 1
    stack = [(0, len(pts) - 1)]
    while stack:
        a, b = stack.pop()
        ax, ay = pts[a]; bx, by = pts[b]
        dx, dy = bx - ax, by - ay
        norm = math.hypot(dx, dy)
        worst, wi = tol, -1
        for i in range(a + 1, b):
            px, py = pts[i]
            d = (abs(dy * px - dx * py + bx * ay - by * ax) / norm
                 if norm else math.hypot(px - ax, py - ay))
            if d > worst:
                worst, wi = d, i
        if wi > 0:
            keep[wi] = 1
            stack.append((a, wi)); stack.append((wi, b))
    return [p for p, k in zip(pts, keep) if k]


def uvarint(out, v):
    while True:
        b = v & 0x7f; v >>= 7
        if v:
            out.append(b | 0x80)
        else:
            out.append(b); return


def varint(out, v):
    uvarint(out, (v << 1) ^ (v >> 63))


Q = 100000
SKIP = ('lease limit', 'overlay limit')
TIER_KM = (3000.0, 1000.0)          # tier 1 >= 3000 km, tier 2 >= 1000 km


def km_of(pts):
    L = 0.0
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        c = math.cos(math.radians((y0 + y1) / 2))
        L += math.hypot((x1 - x0) * c, y1 - y0) * 111.32
    return L


raw = {}
for scale in ('10m', '50m'):
    lines, fields = read_lines(fetch(scale), f'ne_{scale}_admin_0_boundary_lines_land')
    cls_of = lambda a: a.get('FEATURECLA') or a.get('featurecla') or ''
    raw[scale] = ([(p, a) for p, a in lines
                   if not any(k in cls_of(a).lower() for k in SKIP)],
                  fields, len(lines))

# Country size: total land-border length per country, from the 10m lines.
border_km = Counter()
for pts, a in raw['10m'][0]:
    L = km_of(pts)
    for side in ('ADM0_A3_L', 'ADM0_A3_R'):
        if a.get(side):
            border_km[a[side]] += L


def tier_of(a):
    sides = [a.get('ADM0_A3_L'), a.get('ADM0_A3_R')]
    if not all(sides):
        return 3
    small = min(border_km[c] for c in sides)
    return 1 if small >= TIER_KM[0] else (2 if small >= TIER_KM[1] else 3)


tiers10 = [tier_of(a) for _, a in raw['10m'][0]]

# 50m lines carry no country codes: take the tier of the nearest 10m border.
# Every 10m segment is filed under each grid cell its bounding box touches,
# so long straight borders (the 49th parallel, the Sahara) are found too.
CELL = 1.0
grid = {}
for li, (pts, _) in enumerate(raw['10m'][0]):
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        for gx in range(math.floor(min(x0, x1) / CELL), math.floor(max(x0, x1) / CELL) + 1):
            for gy in range(math.floor(min(y0, y1) / CELL), math.floor(max(y0, y1) / CELL) + 1):
                grid.setdefault((gx, gy), []).append((x0, y0, x1, y1, li))


def nearest_line(x, y):
    c = math.cos(math.radians(y))
    best, bl = 1e9, None
    gx, gy = math.floor(x / CELL), math.floor(y / CELL)
    for dx in (-1, 0, 1):
        for dy in (-1, 0, 1):
            for x0, y0, x1, y1, li in grid.get((gx + dx, gy + dy), ()):
                ax, ay, bx, by, px = x0 * c, y0, x1 * c, y1, x * c
                vx, vy = bx - ax, by - ay
                t = ((px - ax) * vx + (y - ay) * vy) / (vx * vx + vy * vy or 1e-12)
                t = max(0.0, min(1.0, t))
                d = math.hypot(ax + t * vx - px, ay + t * vy - y)
                if d < best:
                    best, bl = d, li
    return bl, best


tiers50, unmatched50 = [], 0
for pts, _ in raw['50m'][0]:
    # vote with segment midpoints: a line's end vertices sit on tri-points and
    # coasts, where the nearest 10m border may belong to the next pair
    votes = Counter()
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        li, d = nearest_line((x0 + x1) / 2, (y0 + y1) / 2)
        if li is not None and d < 0.5:
            votes[tiers10[li]] += 1
    if votes:
        tiers50.append(votes.most_common(1)[0][0])
    else:
        unmatched50 += 1
        tiers50.append(2)

stats = {'source': 'Natural Earth admin-0 boundary lines, land (public domain)',
         'tier_rule': 'tier of the smaller neighbour by total land-border km: '
                      '1 >= %d, 2 >= %d, else 3' % TIER_KM,
         'border_km_largest': {k: round(v) for k, v in border_km.most_common(12)},
         'border_km_smallest': {k: round(v) for k, v in
                                sorted(border_km.items(), key=lambda kv: kv[1])[:20]}}
for scale, tol, rnd, tiers in (('50m', 0.02, 3, tiers50), ('10m', 5e-5, None, tiers10)):
    lines, fields, n_all = raw[scale]
    classes, enc = [], []
    for (pts, a), tier in zip(lines, tiers):
        s = simplify(pts, tol)
        if rnd is not None:
            s = [(round(x, rnd), round(y, rnd)) for x, y in s]
        q, prev = [], None
        for x, y in s:
            p = (round(x * Q), round(y * Q))
            if p != prev:
                q.append(p); prev = p
        if len(q) < 2:
            continue
        cls = a.get('FEATURECLA') or a.get('featurecla') or ''
        if cls not in classes:
            classes.append(cls)
        enc.append((q, classes.index(cls), tier))
    buf = bytearray()
    uvarint(buf, len(classes))
    for c in classes:
        b = c.encode('utf-8'); uvarint(buf, len(b)); buf += b
    uvarint(buf, len(enc))
    for q, ci, tier in enc:
        uvarint(buf, len(q)); uvarint(buf, ci); uvarint(buf, tier)
        varint(buf, q[0][0]); varint(buf, q[0][1])
        for i in range(1, len(q)):
            varint(buf, q[i][0] - q[i - 1][0])
            varint(buf, q[i][1] - q[i - 1][1])
    gz = gzip.compress(bytes(buf), 9)
    b64 = base64.b64encode(gz)
    out = f'../borders{scale[:-1]}.b64'
    open(out, 'wb').write(b64)
    by_class, km_tier = Counter(), Counter()
    for q, ci, tier in enc:
        by_class[classes[ci]] += 1
        km_tier[tier] += km_of([(x / Q, y / Q) for x, y in q])
    stats[scale] = {
        'file': os.path.basename(out), 'dbf_fields': fields,
        'simplify_tol_deg': tol, 'round_deg': rnd,
        'lines_in_source': n_all, 'lines': len(enc),
        'points': sum(len(q) for q, _, _ in enc),
        'gzip_bytes': len(gz), 'b64_bytes': len(b64),
        'lines_by_class': dict(by_class.most_common()),
        'km_by_tier': {str(k): round(v) for k, v in sorted(km_tier.items())},
    }
    if scale == '50m':
        stats[scale]['unmatched_to_10m'] = unmatched50
    print(scale, json.dumps(stats[scale], indent=1))
print(json.dumps({k: stats[k] for k in ('border_km_largest', 'border_km_smallest')}, indent=1))
json.dump(stats, open('borders_stats.json', 'w'), indent=1)
