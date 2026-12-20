#!/usr/bin/env python3
"""Fine world coastline from Natural Earth 10m (public domain).

Replaces ne_50m simplified at 0.02 deg (~2.2 km tolerance) with the
10m coastline at near-native detail: Douglas-Peucker tolerance
5e-5 deg (~5 m, matching the Bay Area TIGER shoreline tolerance),
coordinates quantized to 1e-5 deg (~1 m), delta+zigzag-varint
encoded, gzipped, base64, split into <1.5 MB parts for the GitHub
connector. The page decodes once, indexes segments into 2-degree
buckets, draws only viewport buckets on canvas, and decimates by
screen-pixel distance at low zoom (full detail emerges as you zoom;
no data is interpolated or smoothed beyond the 5 m tolerance).
"""
import base64, gzip, json, math, os, struct, urllib.request, zipfile

os.chdir(os.path.dirname(os.path.abspath(__file__)))
SRC = 'global-src/ne_10m_coastline.zip'
URL = 'https://naciscdn.org/naturalearth/10m/physical/ne_10m_coastline.zip'
os.makedirs('global-src', exist_ok=True)
if not os.path.exists(SRC):
    urllib.request.urlretrieve(URL, SRC)

with zipfile.ZipFile(SRC) as z:
    shp = z.read('ne_10m_coastline.shp')

# Minimal shapefile PolyLine (type 3) parser.
assert struct.unpack('<i', shp[32:36])[0] == 3
lines, pos = [], 100
while pos < len(shp):
    _, clen = struct.unpack('>ii', shp[pos:pos + 8])
    rec = shp[pos + 8:pos + 8 + clen * 2]
    pos += 8 + clen * 2
    nparts, npts = struct.unpack('<ii', rec[36:44])
    parts = struct.unpack('<%di' % nparts, rec[44:44 + 4 * nparts])
    off = 44 + 4 * nparts
    pts = struct.unpack('<%dd' % (2 * npts), rec[off:off + 16 * npts])
    xy = [(pts[2 * i], pts[2 * i + 1]) for i in range(npts)]
    for k in range(nparts):
        seg = xy[parts[k]:parts[k + 1] if k + 1 < nparts else npts]
        if len(seg) >= 2:
            lines.append(seg)
raw_pts = sum(len(l) for l in lines)
print('raw lines', len(lines), 'points', raw_pts)

def simplify(pts, tol):
    """Iterative Douglas-Peucker in degrees (lon scaled by cos lat)."""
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

TOL = 5e-5
lines = [simplify(l, TOL) for l in lines]
lines = [l for l in lines if len(l) >= 2]
print('simplified points', sum(len(l) for l in lines))

# Quantize 1e-5 deg, drop consecutive duplicates.
Q = 100000
qlines = []
for l in lines:
    q, prev = [], None
    for x, y in l:
        p = (round(x * Q), round(y * Q))
        if p != prev:
            q.append(p); prev = p
    if len(q) >= 2:
        qlines.append(q)
print('quantized lines', len(qlines), 'points', sum(len(l) for l in qlines))

def varint(out, v):  # zigzag
    v = (v << 1) ^ (v >> 63)
    while True:
        b = v & 0x7f; v >>= 7
        if v:
            out.append(b | 0x80)
        else:
            out.append(b); return

def uvarint(out, v):
    while True:
        b = v & 0x7f; v >>= 7
        if v:
            out.append(b | 0x80)
        else:
            out.append(b); return

buf = bytearray()
uvarint(buf, len(qlines))
for q in qlines:
    uvarint(buf, len(q))
    varint(buf, q[0][0]); varint(buf, q[0][1])
    for i in range(1, len(q)):
        varint(buf, q[i][0] - q[i - 1][0])
        varint(buf, q[i][1] - q[i - 1][1])
gz = gzip.compress(bytes(buf), 9)
b64 = base64.b64encode(gz)
print('raw varint', len(buf), 'gzip', len(gz), 'b64', len(b64))

PART = 1400000
parts = [b64[i:i + PART] for i in range(0, len(b64), PART)]
for old in os.listdir('.'):
    if old.startswith('coastline10.b64.part'):
        os.remove(old)
for i, p in enumerate(parts):
    open('coastline10.b64.part%d' % i, 'wb').write(p)
print('parts', len(parts), [len(p) for p in parts])

# Detail comparison vs old 50m/0.02deg file in test regions.
old = json.load(open('coastline_global.geojson'))
oldpts = []
def collect(c):
    if isinstance(c[0], (int, float)):
        oldpts.append(c)
    else:
        for x in c:
            collect(x)
for f in old['features']:
    collect(f['geometry']['coordinates'])
regions = {
    'SF Bay': (-123.0, 37.0, -121.8, 38.3),
    'Norway fjords': (4.5, 58.5, 8.0, 62.5),
    'Netherlands': (3.2, 51.2, 7.3, 53.6),
    'Japan (Honshu)': (129.0, 31.0, 142.0, 41.5),
    'New Zealand': (166.0, -47.5, 179.0, -34.0),
}
stats = {'source': 'Natural Earth 10m coastline (public domain)',
         'simplify_tol_deg': TOL, 'quantize_deg': 1 / Q,
         'lines': len(qlines), 'points': sum(len(l) for l in qlines),
         'raw_points': raw_pts, 'gzip_bytes': len(gz),
         'b64_bytes': len(b64), 'parts': len(parts), 'regions': {}}
for name, (x0, y0, x1, y1) in regions.items():
    o = sum(1 for x, y in oldpts if x0 <= x <= x1 and y0 <= y <= y1)
    n = sum(1 for q in qlines for x, y in q
            if x0 * Q <= x <= x1 * Q and y0 * Q <= y <= y1 * Q)
    stats['regions'][name] = {'old_points': o, 'new_points': n}
    print(name, 'old', o, 'new', n)
json.dump(stats, open('coastline10_stats.json', 'w'), indent=1)
