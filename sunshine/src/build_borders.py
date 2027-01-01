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

Each line keeps two Natural Earth attributes: featurecla (international
boundary, disputed, line of control, ...) and scalerank, Natural Earth's
importance rank for the line (0 most important). Natural Earth's own min_zoom
is 0 for 98% of these lines, so it cannot stagger them; the page instead maps
scalerank to the zoom at which a line appears, so borders come in as one
zooms in, the way the city labels do by tier.

Encoding (same varints as coastline10, little-endian base-128, zigzag for
signed): uvar nClasses, then per class uvar len + UTF-8 name; uvar nLines;
per line uvar nPoints, uvar class index, uvar scalerank, then
svar x0, y0 and svar deltas, in units of 1e-5 deg. gzip -9, base64.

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
stats = {'source': 'Natural Earth admin-0 boundary lines, land (public domain)'}
for scale, tol, rnd in (('50m', 0.02, 3), ('10m', 5e-5, None)):
    base = f'ne_{scale}_admin_0_boundary_lines_land'
    lines, fields = read_lines(fetch(scale), base)
    raw_pts = sum(len(p) for p, _ in lines)
    classes, enc = [], []
    mz_missing = 0
    for pts, a in lines:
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
        sr = a.get('SCALERANK', a.get('scalerank'))
        if sr is None:
            mz_missing += 1
            sr = 0.0
        if cls not in classes:
            classes.append(cls)
        enc.append((q, classes.index(cls), max(0, int(round(sr))), a))
    buf = bytearray()
    uvarint(buf, len(classes))
    for c in classes:
        b = c.encode('utf-8'); uvarint(buf, len(b)); buf += b
    uvarint(buf, len(enc))
    for q, ci, sr, _ in enc:
        uvarint(buf, len(q)); uvarint(buf, ci); uvarint(buf, sr)
        varint(buf, q[0][0]); varint(buf, q[0][1])
        for i in range(1, len(q)):
            varint(buf, q[i][0] - q[i - 1][0])
            varint(buf, q[i][1] - q[i - 1][1])
    gz = gzip.compress(bytes(buf), 9)
    b64 = base64.b64encode(gz)
    out = f'../borders{scale[:-1]}.b64'
    open(out, 'wb').write(b64)
    by_class = Counter()
    by_sr = Counter()
    for q, ci, sr, _ in enc:
        by_class[classes[ci]] += 1
        by_sr[sr] += 1
    stats[scale] = {
        'file': os.path.basename(out), 'dbf_fields': fields,
        'simplify_tol_deg': tol, 'round_deg': rnd,
        'lines': len(enc), 'points': sum(len(q) for q, _, _, _ in enc),
        'raw_points': raw_pts, 'scalerank_missing': mz_missing,
        'gzip_bytes': len(gz), 'b64_bytes': len(b64),
        'lines_by_class': dict(by_class.most_common()),
        'lines_by_scalerank': {str(k): v for k, v in sorted(by_sr.items())},
        'km_by_scalerank': {},
    }
    km, pair_km, pair_sr = Counter(), Counter(), {}
    for q, ci, sr, a in enc:
        L = 0.0
        for (x0, y0), (x1, y1) in zip(q, q[1:]):
            c = math.cos(math.radians((y0 + y1) / 2 / Q))
            L += math.hypot((x1 - x0) / Q * c, (y1 - y0) / Q) * 111.32
        km[sr] += L
        pair = ' / '.join(sorted(filter(None, (a.get('ADM0_A3_L'), a.get('ADM0_A3_R'))))) \
            or a.get('NAME') or '?'
        pair_km[pair] += L
        pair_sr.setdefault(pair, Counter())[sr] += 1
    stats[scale]['km_by_scalerank'] = {str(k): round(v) for k, v in sorted(km.items())}
    stats[scale]['pairs'] = {p: {'km': round(v), 'scalerank': dict(pair_sr[p])}
                             for p, v in pair_km.most_common()}
    print(scale, json.dumps(stats[scale], indent=1))
json.dump(stats, open('borders_stats.json', 'w'), indent=1)
