#!/usr/bin/env python3
"""Coconut palm sightings: the database behind the sunshine map's
"Coconut: palm sightings" layer.

Two ways in:

* A GitHub issue opened with the coconut-sighting form
  (.github/ISSUE_TEMPLATE/coconut-sighting.yml). Committee members listed in
  sightings/committee.json vote by commenting ``/verify`` or
  ``/reject <reason>``. Once ``quorum`` members have verified it, and more of
  them have verified than rejected, the photo is copied into sightings/img
  and the sighting goes on the map. Until then it sits in the verification
  queue, which the map shows without the photo.
* The map's upload form, through the upload service in sunshine/upload-worker
  (a Cloudflare Worker). It stores the photo, already re-saved without
  metadata, on the sighting-uploads branch and opens the same kind of issue,
  marked as an upload; from there it is reviewed like any other report.
* Original photos committed to sightings/inbox/ by a committee member, for
  example HEIC or JPEG files straight off a phone. These are the
  committee's own records, so they count as verified by whoever pushed them.

The committee itself changes the same way: the map's Committee panel files a
committee-application or committee-removal issue through the upload service
(which keeps the applicant's email privately, never in the repository), and
only the chair's reply, /approve or /decline, decides it. An approved
application adds the member, or updates the profile of one already on the
committee; an approved removal takes them off. The chair cannot be removed
that way.

Where a sighting is comes from, in order:
  1. the issue form's latitude/longitude (the map fills these in from the
     photo when a contributor starts there);
  2. the photo's own GPS metadata: the Exif block of a JPEG, PNG or WebP, or
     the Exif item inside an HEIC/HEIF file, as iPhones write it;
  3. coordinates written into the file name, as in
     coconut_obs3_-13.129858_-76.363669.jpg.
Inbox files skip step 1.

Writes sightings/sightings.json, which the page reads. Published photos are
re-encoded without any metadata: the location is published on purpose, the
camera model, serial numbers and the rest are not.

Run by .github/workflows/coconut_sightings.yml. ``--offline`` skips GitHub
(inbox and committee records only) and keeps issue records already in
sightings.json, for local use.
"""
import argparse
import datetime as dt
import hashlib
import io
import json
import math
import os
import re
import struct
import subprocess
import sys
from pathlib import Path
from urllib.parse import quote, urlparse

HERE = Path(__file__).resolve().parent            # sunshine/src
SITE = HERE.parent                                # sunshine
DB = SITE / 'sightings'
IMG = DB / 'img'
INBOX = DB / 'inbox'
OUT = DB / 'sightings.json'
DIRECT = DB / 'direct.json'
COMMITTEE = DB / 'committee.json'

SITE_URL = 'https://anglil.github.io/sunshine/'
LABEL_MAIN = 'coconut-sighting'
STATUS_LABELS = {
    'in-review': ('fbca04', 'Coconut sighting waiting for committee review'),
    'verified': ('0b3d24', 'Coconut sighting verified and on the map'),
    'needs-info': ('d93f0b', 'Coconut sighting missing a photo, a location or a confirmation'),
    'rejected': ('6e7781', 'Coconut sighting not accepted by the committee'),
}
LABEL_MAIN_STYLE = ('2d6a4f', 'Report of a coconut palm for the sunshine map')
MARK = '<!-- coconut-sightings:'
CMARK = '<!-- coconut-sightings-chair:'      # marks the workflow's comments on committee issues
COMMITTEE_LABELS = {
    'committee-application': ('1d76db', 'Request to join the sightings committee'),
    'committee-removal': ('b60205', 'Request to remove a member of the sightings committee'),
    'approved': ('0e8a16', 'Approved by the committee chair'),
    'declined': ('6e7781', 'Declined by the committee chair'),
}
COMMITTEE_KINDS = {'Committee application:': 'committee-application',
                   'Committee removal request:': 'committee-removal'}
LOGIN_RE = re.compile(r'[A-Za-z0-9](?:[A-Za-z0-9]|-(?=[A-Za-z0-9])){0,38}')
BOT = 'github-actions[bot]'
WEB_MAX, THUMB_MAX = 1600, 480
MAX_DOWNLOAD = 30 * 2 ** 20
MAX_PIXELS = 120_000_000
PHOTO_EXT = ('.jpg', '.jpeg', '.png', '.webp', '.heic', '.heif')
ATTACHMENT_HOSTS = ('github.com', 'user-images.githubusercontent.com',
                    'private-user-images.githubusercontent.com')
REPO = 'anglil/anglil.github.io'          # set from --repo in main()
UPLOAD_BRANCH = 'sighting-uploads'        # where the upload service stores photos
UPLOAD_MARK = '<!-- coconut-sightings:upload'
MISMATCH_KM = 2.0


# ---------------------------------------------------------------- metadata
# A photo's position and date live in a TIFF-structured Exif block. Each
# container keeps that block somewhere different; these find it without
# decoding any pixels, so an unreviewed upload is never handed to an image
# decoder just to read its location.

_TIFF_SIZES = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 7: 1, 9: 4, 10: 8, 13: 4}


def _tiff_meta(buf, base):
    """{'lat', 'lon', 'captured'} from a TIFF/Exif block at buf[base:]."""
    n = len(buf) - base
    if n < 8:
        return {}
    e = {b'II': '<', b'MM': '>'}.get(bytes(buf[base:base + 2]))
    if not e:
        return {}

    def u16(o):
        return struct.unpack_from(e + 'H', buf, base + o)[0]

    def u32(o):
        return struct.unpack_from(e + 'I', buf, base + o)[0]

    if u16(2) != 42:
        return {}

    def ifd(off):
        out = {}
        if off < 8 or off + 2 > n:
            return out
        cnt = u16(off)
        if off + 2 + 12 * cnt > n:
            return out
        for k in range(cnt):
            p = off + 2 + 12 * k
            tag, typ, count = u16(p), u16(p + 2), u32(p + 4)
            size = _TIFF_SIZES.get(typ, 0) * count
            if not size or count > 4096:
                continue
            vo = p + 8 if size <= 4 else u32(p + 8)
            if vo + size > n:
                continue
            out[tag] = (typ, count, vo)
        return out

    def text(ent):
        typ, count, vo = ent
        raw = bytes(buf[base + vo:base + vo + count]).split(b'\0')[0]
        return raw.decode('ascii', 'replace').strip()

    def pointer(ent):
        typ, count, vo = ent
        return u16(vo) if typ == 3 else u32(vo)

    def rationals(ent):
        typ, count, vo = ent
        if typ not in (5, 10):
            return []
        out = []
        for k in range(count):
            a, b = u32(vo + 8 * k), u32(vo + 8 * k + 4)
            if typ == 10:
                a = a - (1 << 32) if a >= 1 << 31 else a
                b = b - (1 << 32) if b >= 1 << 31 else b
            out.append(a / b if b else float('nan'))
        return out

    def degrees(vals):
        if not vals or any(v != v for v in vals):
            return None
        d = vals[0] + (vals[1] / 60 if len(vals) > 1 else 0) + (vals[2] / 3600 if len(vals) > 2 else 0)
        return d

    meta = {}
    i0 = ifd(u32(4))
    gps = ifd(pointer(i0[0x8825])) if 0x8825 in i0 else {}
    exif = ifd(pointer(i0[0x8769])) if 0x8769 in i0 else {}
    if all(t in gps for t in (1, 2, 3, 4)):
        lat, lon = degrees(rationals(gps[2])), degrees(rationals(gps[4]))
        if lat is not None and lon is not None:
            if text(gps[1]).upper().startswith('S'):
                lat = -lat
            if text(gps[3]).upper().startswith('W'):
                lon = -lon
            # 0,0 is what a camera with no fix writes, not a place in the Gulf of Guinea
            if abs(lat) <= 90 and abs(lon) <= 180 and (abs(lat) > 1e-6 or abs(lon) > 1e-6):
                meta['lat'], meta['lon'] = round(lat, 6), round(lon, 6)
    # DateTimeOriginal is local time; the GPS date stamp is UTC; DateTime is
    # when the file was last written. Take the first that parses.
    for ent in (exif.get(0x9003), gps.get(29), i0.get(0x0132)):
        if ent:
            d = _date(text(ent))
            if d:
                meta['captured'] = d
                break
    return meta


def _date(s):
    m = re.match(r'(\d{4})[:\-](\d{2})[:\-](\d{2})', s or '')
    if not m:
        return None
    try:
        d = dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None
    return d.isoformat() if 1990 <= d.year <= 2100 else None


def _jpeg_exif(buf):
    if bytes(buf[:2]) != b'\xff\xd8':
        return None
    p = 2
    while p + 4 <= len(buf):
        if buf[p] != 0xFF:
            return None
        m = buf[p + 1]
        if m == 0xFF:                         # fill byte
            p += 1
            continue
        if m == 0x01 or 0xD0 <= m <= 0xD8:    # markers without a length
            p += 2
            continue
        if m in (0xD9, 0xDA):                 # end of image / start of scan
            return None
        seg = struct.unpack_from('>H', buf, p + 2)[0]
        if m == 0xE1 and bytes(buf[p + 4:p + 10]) == b'Exif\0\0':
            return p + 10
        p += 2 + seg
    return None


def _boxes(buf, start, end):
    p = start
    while p + 8 <= end:
        size, typ = struct.unpack_from('>I4s', buf, p)
        hdr = 8
        if size == 1:
            if p + 16 > end:
                return
            size, hdr = struct.unpack_from('>Q', buf, p + 8)[0], 16
        elif size == 0:
            size = end - p
        if size < hdr or p + size > end:
            return
        yield typ, p + hdr, p + size
        p += size


def _heif_exif(buf):
    """Bytes of the Exif item in an HEIC/HEIF (ISO BMFF) file, or None."""
    if len(buf) < 16 or bytes(buf[4:8]) != b'ftyp':
        return None
    meta = next(((s, e) for t, s, e in _boxes(buf, 0, len(buf)) if t == b'meta'), None)
    if not meta:
        return None
    kids = {}
    for t, s, e in _boxes(buf, meta[0] + 4, meta[1]):   # meta is a FullBox
        kids.setdefault(t, (s, e))
    if b'iinf' not in kids or b'iloc' not in kids:
        return None
    s, e = kids[b'iinf']
    p = s + 4 + (2 if buf[s] == 0 else 4)
    exif_id = None
    for t, bs, be in _boxes(buf, p, e):
        if t != b'infe' or buf[bs] < 2:
            continue
        q = bs + 4
        if buf[bs] == 2:
            iid, q = struct.unpack_from('>H', buf, q)[0], q + 2
        else:
            iid, q = struct.unpack_from('>I', buf, q)[0], q + 4
        if bytes(buf[q + 2:q + 6]) == b'Exif':
            exif_id = iid
            break
    if exif_id is None:
        return None
    s, e = kids[b'iloc']
    ver, p = buf[s], s + 4
    pos = [p + 2]
    off_sz, len_sz, base_sz = buf[p] >> 4, buf[p] & 15, buf[p + 1] >> 4
    idx_sz = buf[p + 1] & 15 if ver in (1, 2) else 0

    def rd(nbytes):
        v = int.from_bytes(buf[pos[0]:pos[0] + nbytes], 'big') if nbytes else 0
        pos[0] += nbytes
        return v

    for _ in range(rd(2) if ver < 2 else rd(4)):
        iid = rd(2) if ver < 2 else rd(4)
        method = rd(2) & 15 if ver in (1, 2) else 0
        rd(2)                                  # data_reference_index
        base = rd(base_sz)
        extents = []
        for _ in range(rd(2)):
            if idx_sz:
                rd(idx_sz)
            extents.append((rd(off_sz), rd(len_sz)))
        if pos[0] > e:
            return None
        if iid != exif_id:
            continue
        if method == 0:
            origin = 0
        elif method == 1 and b'idat' in kids:
            origin = kids[b'idat'][0]
        else:
            return None
        return b''.join(bytes(buf[origin + base + o:origin + base + o + n]) for o, n in extents)
    return None


def _tiff_in_item(item):
    """An HEIF Exif item starts with the offset of its TIFF header."""
    if not item or len(item) < 12:
        return None
    off = struct.unpack_from('>I', item, 0)[0]
    for start in (4 + off, item.find(b'Exif\0\0') + 6 if b'Exif\0\0' in item[:64] else -1):
        if 0 <= start < len(item) - 8 and item[start:start + 4] in (b'II*\0', b'MM\0*'):
            return start
    for sig in (b'MM\0*', b'II*\0'):
        k = item.find(sig, 0, 64)
        if k >= 0:
            return k
    return None


def _png_exif(buf):
    if bytes(buf[:8]) != b'\x89PNG\r\n\x1a\n':
        return None
    p = 8
    while p + 12 <= len(buf):
        length, typ = struct.unpack_from('>I4s', buf, p)
        if typ == b'eXIf':
            return p + 8
        if typ == b'IEND':
            return None
        p += 12 + length
    return None


def _webp_exif(buf):
    if bytes(buf[:4]) != b'RIFF' or bytes(buf[8:12]) != b'WEBP':
        return None
    p = 12
    while p + 8 <= len(buf):
        typ, size = struct.unpack_from('<4sI', buf, p)
        if typ == b'EXIF':
            s = p + 8
            return s + 6 if bytes(buf[s:s + 6]) == b'Exif\0\0' else s
        p += 8 + size + (size & 1)
    return None


NAME_COORDS = re.compile(r'(?<![\d.])([+-]?\d{1,2}\.\d{3,})[ _,;]+([+-]?\d{1,3}\.\d{3,})(?![\d.])')


def coords_from_name(name):
    stem = os.path.basename(name or '')
    root, ext = os.path.splitext(stem)
    # GitHub's alt text drops the extension, so "..._-76.363669" must keep
    # its decimals: only an extension that starts with a letter is one
    if re.fullmatch(r'\.[A-Za-z][A-Za-z0-9]{0,4}', ext):
        stem = root
    for m in NAME_COORDS.finditer(stem):
        lat, lon = float(m.group(1)), float(m.group(2))
        if abs(lat) <= 90 and abs(lon) <= 180:
            return round(lat, 6), round(lon, 6)
    return None


def read_photo_meta(data, name=''):
    """Location and date a photo carries, with where the location came from.

    -> {'lat', 'lon', 'captured', 'coords_from'}; keys missing when unknown.
    """
    buf = memoryview(data) if data else memoryview(b'')
    meta = {}
    try:
        base = _jpeg_exif(buf)
        if base is None:
            base = _png_exif(buf)
        if base is None:
            base = _webp_exif(buf)
        if base is not None:
            meta = _tiff_meta(buf, base)
        else:
            item = _heif_exif(buf)
            start = _tiff_in_item(item)
            if start is not None:
                meta = _tiff_meta(memoryview(item), start)
    except (struct.error, IndexError, ValueError):
        meta = {}
    if 'lat' in meta:
        meta['coords_from'] = 'photo GPS'
    else:
        c = coords_from_name(name)
        if c:
            meta['lat'], meta['lon'] = c
            meta['coords_from'] = 'file name'
    return meta


# ---------------------------------------------------------------- photos

def web_copies(data, stem):
    """Write IMG/<stem>.jpg and IMG/<stem>_t.jpg with no metadata; -> (w, h)."""
    from PIL import Image, ImageOps
    try:
        import pillow_heif
        pillow_heif.register_heif_opener()
    except ImportError:
        pass
    Image.MAX_IMAGE_PIXELS = MAX_PIXELS
    im = Image.open(io.BytesIO(data))
    im.load()
    im = ImageOps.exif_transpose(im)
    icc = im.info.get('icc_profile')
    if im.mode not in ('RGB', 'L'):
        im = im.convert('RGBA').convert('RGB') if 'A' in im.mode else im.convert('RGB')
    if icc:
        # phones shoot Display P3; the copies carry no profile, so bring
        # the pixels to sRGB, which is what a browser assumes without one
        try:
            from PIL import ImageCms
            src = ImageCms.ImageCmsProfile(io.BytesIO(icc))
            im = ImageCms.profileToProfile(im, src, ImageCms.createProfile('sRGB'),
                                           outputMode='RGB')
        except Exception:
            pass
    im = im.convert('RGB')
    IMG.mkdir(parents=True, exist_ok=True)
    full = im.copy()
    full.thumbnail((WEB_MAX, WEB_MAX), Image.LANCZOS)
    full.save(IMG / f'{stem}.jpg', 'JPEG', quality=84, optimize=True, progressive=True)
    thumb = im.copy()
    thumb.thumbnail((THUMB_MAX, THUMB_MAX), Image.LANCZOS)
    thumb.save(IMG / f'{stem}_t.jpg', 'JPEG', quality=80, optimize=True, progressive=True)
    return full.size


def image_size(path):
    from PIL import Image
    with Image.open(path) as im:
        return im.size


def km_between(a, b):
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 6371.0 * 2 * math.asin(min(1.0, math.sqrt(h)))


# ---------------------------------------------------------------- issue form

FORM_KEYS = [('photo', 'photo'), ('latitude', 'latitude'), ('longitude', 'longitude'),
             ('date taken', 'captured'), ('where the coordinates came from', 'source'),
             ('credit', 'credit'), ('notes', 'notes'), ('confirmations', 'terms')]


COMMITTEE_FORM_KEYS = [('name', 'name'), ('github username', 'login'), ('about', 'bio'),
                       ('member', 'member'), ('reason', 'reason'), ('requested by', 'requester')]


def parse_form(body, keys=None):
    """Sections of an issue-form body, keyed by field id."""
    keys = keys or FORM_KEYS
    out, key = {}, None
    for line in (body or '').replace('\r\n', '\n').split('\n'):
        h = re.match(r'###\s+(.+?)\s*$', line)
        if h:
            label = h.group(1).lower()
            key = next((k for lab, k in keys if label.startswith(lab)), None)
            if key:
                out[key] = ''
            continue
        if key:
            out[key] += line + '\n'
    for k, v in out.items():
        v = v.strip()
        out[k] = '' if v == '_No response_' else v
    return out


def clean_text(s, limit):
    s = re.sub(r'[\x00-\x08\x0b-\x1f\x7f]', '', s or '')
    s = re.sub(r'<!--.*?-->', '', s, flags=re.S)
    s = re.sub(r'\s+', ' ', s).strip()
    return s[:limit]


def upload_path(url, repo=None):
    """'uploads/...' for a photo the upload service stored, else None."""
    u = urlparse(url)
    prefix = f'/{repo or REPO}/{UPLOAD_BRANCH}/'
    if (u.hostname or '').lower() == 'raw.githubusercontent.com' and u.path.startswith(prefix + 'uploads/') \
            and '..' not in u.path and not u.query:
        return u.path[len(prefix):]
    return None


def allowed_photo_url(url, repo=None):
    u = urlparse(url)
    host = (u.hostname or '').lower()
    if u.scheme != 'https':
        return False
    if host in ATTACHMENT_HOSTS:
        return host != 'github.com' or u.path.startswith('/user-attachments/')
    return upload_path(url, repo) is not None


MD_ESCAPE = re.compile(r'\\([\\`*_{}\[\]()#+\-.!|<>~])')


def form_text(s, limit):
    """A free-text form answer: Markdown backslash escapes undone, then cleaned."""
    return clean_text(MD_ESCAPE.sub(r'\1', s or ''), limit)


def photo_links(text, repo=None):
    """[(url, file name)] for photos attached in the Photo box."""
    found = []
    for m in re.finditer(r'!\[([^\]]*)\]\((https?://[^)\s]+)\)', text):
        found.append((m.group(2), m.group(1)))
    for m in re.finditer(r'<img\b[^>]*>', text, re.I):
        tag = m.group(0)
        src = re.search(r'\bsrc="(https?://[^"]+)"', tag)
        alt = re.search(r'\balt="([^"]*)"', tag)
        if src:
            found.append((src.group(1), alt.group(1) if alt else ''))
    # a photo attached as a file link, e.g. an original .heic
    for m in re.finditer(r'(?<!!)\[([^\]]+)\]\((https?://[^)\s]+)\)', text):
        if m.group(1).lower().endswith(PHOTO_EXT):
            found.append((m.group(2), m.group(1)))
    out, seen = [], set()
    for url, name in found:
        if not allowed_photo_url(url, repo):
            continue
        if url not in seen:
            seen.add(url)
            out.append((url, name))
    return out


def parse_coord(s, axis):
    """Decimal degrees from '-13.129858', '13.129858 S' or '13.13°S'; None if blank."""
    s = (s or '').strip().replace('\u2212', '-')
    if not s:
        return None
    if re.fullmatch(r'[+-]?\d{1,3},\d+\s*°?\s*[NSEWnsew]?', s):      # decimal comma
        s = s.replace(',', '.')
    m = re.fullmatch(r'([+-]?\d{1,3}(?:\.\d+)?)\s*°?\s*([NSEWnsew])?', s)
    if not m:
        raise ValueError(f'{axis} "{s[:20]}" is not a decimal number of degrees')
    v = float(m.group(1))
    hemi = (m.group(2) or '').upper()
    if hemi in ('S', 'W'):
        v = -abs(v)
    limit = 90 if axis == 'latitude' else 180
    if abs(v) > limit:
        raise ValueError(f'{axis} must be between -{limit} and {limit}')
    if hemi and ((axis == 'latitude') != (hemi in 'NS')):
        raise ValueError(f'{axis} has a {hemi} hemisphere letter')
    return round(v, 6)


def form_coords(f):
    """(lat, lon) from the form, None when both are blank. Raises on bad input."""
    la, lo = (f.get('latitude') or '').strip(), (f.get('longitude') or '').strip()
    if la and not lo:                       # both pasted into the first box
        m = re.fullmatch(r'\s*([^,;\s]+(?:\s*[NSns])?)\s*[,;\s]\s*([^,;\s]+(?:\s*[EWew])?)\s*', la)
        if m:
            la, lo = m.group(1), m.group(2)
    if not la and not lo:
        return None
    if not la or not lo:
        raise ValueError('enter both latitude and longitude, or neither')
    lat, lon = parse_coord(la, 'latitude'), parse_coord(lo, 'longitude')
    if abs(lat) < 1e-9 and abs(lon) < 1e-9:
        raise ValueError('0, 0 is not a real location')
    return lat, lon


# ---------------------------------------------------------------- committee

def load_committee():
    c = json.loads(COMMITTEE.read_text())
    members = [m for m in c.get('members', []) if m.get('login')]
    chair = c.get('chair') or (members[0]['login'] if members else '')
    if chair and chair.lower() not in {m['login'].lower() for m in members}:
        members.insert(0, {'login': chair, 'name': chair})
    q = max(1, int(c.get('quorum', 1)))
    return {'members': members, 'quorum': q, 'allow_self_verify': bool(c.get('allow_self_verify', False)),
            'chair': chair, 'by_login': {m['login'].lower(): m for m in members}}


def save_committee(committee):
    raw = json.loads(COMMITTEE.read_text())
    raw['chair'] = committee['chair']
    raw['members'] = [{k: m[k] for k in ('login', 'name', 'bio', 'since') if m.get(k) is not None}
                      for m in committee['members']]
    COMMITTEE.write_text(json.dumps(raw, indent=1, ensure_ascii=False) + '\n')


def looks_like_committee(issue):
    title = issue.get('title') or ''
    return next((k for prefix, k in COMMITTEE_KINDS.items() if title.startswith(prefix)), None)


def chair_decision(comments, chair):
    """The chair's latest /approve or /decline, as (verb, reason); None if neither."""
    decision = None
    for c in comments:
        if ((c.get('user') or {}).get('login') or '').lower() != (chair or '').lower():
            continue
        m = re.match(r'\s*/(approve|decline)\b[ \t]*([^\n]*)', c.get('body') or '', re.I)
        if m:
            decision = (m.group(1).lower(), clean_text(m.group(2), 200))
    return decision


def last_mark(comments, mark):
    last = None
    for c in comments:
        if (c.get('user') or {}).get('login') == BOT and mark in (c.get('body') or ''):
            m = re.search(re.escape(mark) + r'([\w:\-]+) -->', c['body'])
            last = m.group(1) if m else last
    return last


def process_committee(gh, committee, today, extra=()):
    """Apply the chair's decisions on open committee issues. True if the committee changed."""
    chair = committee['chair']
    issues = {}
    for kind in ('committee-application', 'committee-removal'):
        for i in gh.issues(kind):
            issues[i['number']] = (kind, i)
    for i in extra:                  # the event's issue, filed before its label existed
        kind = looks_like_committee(i)
        if kind and i['number'] not in issues:
            issues[i['number']] = (kind, gh.issue(i['number']))
    changed = False
    for n in sorted(issues):
        kind, issue = issues[n]
        if issue.get('state') != 'open':
            continue
        if kind not in {l['name'] for l in issue.get('labels', [])}:
            gh.add_labels(n, [kind])
        comments = gh.comments(n)
        last = last_mark(comments, CMARK)
        decision = chair_decision(comments, chair)
        say = lambda text, key: gh.comment(n, f'{text}\n\n{CMARK}{key} -->')
        if not decision:
            if last is None:
                what = 'application' if kind == 'committee-application' else 'removal request'
                say(f'Thanks. The committee chair (@{chair}) reviews every {what} and replies '
                    f'`/approve` or `/decline <reason>`.', 'pending')
            continue
        verb, reason = decision
        if verb == 'decline':
            say('Declined by the chair' + (f': {reason}' if reason else '.'), 'declined')
            gh.add_labels(n, ['declined'])
            gh.close(n, 'not_planned')
            print(f'committee #{n}: declined')
            continue
        f = parse_form(issue.get('body'), COMMITTEE_FORM_KEYS)
        if kind == 'committee-application':
            login = MD_ESCAPE.sub(r'\1', f.get('login', '')).strip().lstrip('@')
            name, bio = form_text(f.get('name', ''), 60), form_text(f.get('bio', ''), 300)
            if not LOGIN_RE.fullmatch(login) or not name:
                if last != 'invalid':
                    say('This application has no valid name or GitHub username, so it cannot be '
                        'applied. Edit it and reply `/approve` again.', 'invalid')
                continue
            member = committee['by_login'].get(login.lower())
            if member:
                member.update(name=name, bio=bio)
                text = f"Approved by the chair: @{login}'s committee profile is updated."
            else:
                committee['members'].append({'login': login, 'name': name, 'bio': bio, 'since': today})
                text = (f'Approved by the chair. Welcome to the committee, @{login}! From now on your '
                        '`/verify` and `/reject` replies on coconut-sighting reports count.')
        else:
            login = MD_ESCAPE.sub(r'\1', f.get('member', '')).strip().lstrip('@')
            if login.lower() == (chair or '').lower():
                say('The chair cannot be removed through a request.', 'declined')
                gh.add_labels(n, ['declined'])
                gh.close(n, 'not_planned')
                continue
            if login.lower() not in committee['by_login']:
                say(f'{login or "That account"} is not on the committee, so there is nothing to remove.',
                    'approved')
                gh.add_labels(n, ['approved'])
                gh.close(n, 'completed')
                continue
            committee['members'] = [m for m in committee['members'] if m['login'].lower() != login.lower()]
            text = f'Approved by the chair: {login} is no longer on the committee.'
        committee['by_login'] = {m['login'].lower(): m for m in committee['members']}
        changed = True
        say(text, 'approved')
        gh.add_labels(n, ['approved'])
        gh.close(n, 'completed')
        print(f'committee #{n}: approved ({kind}, {login})')
    return changed


def member_name(committee, login):
    m = committee['by_login'].get(login.lower())
    return (m.get('name') or m['login']) if m else login


def tally(issue, comments, committee):
    """Latest /verify or /reject per committee member, in comment order."""
    author = ((issue.get('user') or {}).get('login') or '').lower()
    if UPLOAD_MARK in (issue.get('body') or ''):
        author = ''                   # filed by the upload service for an anonymous visitor
    votes = {}
    for c in comments:
        login = ((c.get('user') or {}).get('login') or '').lower()
        if login not in committee['by_login']:
            continue
        if login == author and not committee['allow_self_verify']:
            continue
        m = re.match(r'\s*/(verify|approve|reject)\b[ \t]*([^\n]*)', c.get('body') or '', re.I)
        if m:
            kind = 'reject' if m.group(1).lower() == 'reject' else 'verify'
            votes[login] = (kind, clean_text(m.group(2), 200), (c.get('created_at') or '')[:10])
    return votes


# ---------------------------------------------------------------- GitHub

class GitHub:
    def __init__(self, repo, token):
        import requests
        self.requests = requests
        self.repo, self.token = repo, token
        self.api = f'https://api.github.com/repos/{repo}'
        self.s = requests.Session()
        self.s.headers.update({'Authorization': f'Bearer {token}',
                               'Accept': 'application/vnd.github+json',
                               'X-GitHub-Api-Version': '2022-11-28',
                               'User-Agent': 'coconut-sightings'})

    def _all(self, url, params):
        out, page = [], 1
        while True:
            r = self.s.get(url, params={**params, 'per_page': 100, 'page': page}, timeout=30)
            r.raise_for_status()
            batch = r.json()
            out += batch
            if len(batch) < 100:
                return out
            page += 1

    def issues(self, label=LABEL_MAIN):
        return [i for i in self._all(f'{self.api}/issues', {'state': 'all', 'labels': label})
                if 'pull_request' not in i]

    def issue(self, number):
        r = self.s.get(f'{self.api}/issues/{number}', timeout=30)
        r.raise_for_status()
        return r.json()

    def comments(self, number):
        return self._all(f'{self.api}/issues/{number}/comments', {})

    def ensure_label(self, name, color, desc):
        r = self.s.get(f'{self.api}/labels/{quote(name)}', timeout=30)
        if r.status_code == 404:
            self.s.post(f'{self.api}/labels', json={'name': name, 'color': color,
                                                     'description': desc}, timeout=30).raise_for_status()

    def add_labels(self, number, names):
        self.s.post(f'{self.api}/issues/{number}/labels', json={'labels': names},
                    timeout=30).raise_for_status()

    def remove_label(self, number, name):
        r = self.s.delete(f'{self.api}/issues/{number}/labels/{quote(name)}', timeout=30)
        if r.status_code not in (200, 404):
            r.raise_for_status()

    def comment(self, number, body):
        self.s.post(f'{self.api}/issues/{number}/comments', json={'body': body},
                    timeout=30).raise_for_status()

    def delete_upload(self, path):
        """Remove a photo from the uploads branch (it stays in that branch's history)."""
        r = self.s.get(f'{self.api}/contents/{quote(path)}', params={'ref': UPLOAD_BRANCH}, timeout=30)
        if r.status_code == 404:
            return
        r.raise_for_status()
        self.s.delete(f'{self.api}/contents/{quote(path)}', timeout=30, json={
            'message': f'Remove rejected sighting photo {os.path.basename(path)}',
            'sha': r.json()['sha'], 'branch': UPLOAD_BRANCH}).raise_for_status()

    def close(self, number, reason):
        self.s.patch(f'{self.api}/issues/{number}', json={'state': 'closed', 'state_reason': reason},
                     timeout=30).raise_for_status()

    def download(self, url):
        host = (urlparse(url).hostname or '').lower()
        if not allowed_photo_url(url, self.repo):
            raise ValueError(f'not a photo this pipeline fetches: {host}')
        headers = {'User-Agent': 'coconut-sightings'}
        if host == 'github.com':
            # requests drops this header if the attachment redirects to another host
            headers['Authorization'] = f'Bearer {self.token}'
        with self.requests.get(url, headers=headers, stream=True, timeout=60) as r:
            r.raise_for_status()
            data = bytearray()
            for chunk in r.iter_content(1 << 16):
                data += chunk
                if len(data) > MAX_DOWNLOAD:
                    raise ValueError('photo is larger than 30 MB')
        return bytes(data)


def looks_like_sighting(issue):
    title = (issue.get('title') or '').lower()
    body = issue.get('body') or ''
    return title.startswith('coconut sighting') and '### Photo' in body


# ---------------------------------------------------------------- review

def review(issue, comments, committee, download):
    """What the committee and the form say about one issue."""
    f = parse_form(issue.get('body'))
    photos = photo_links(f.get('photo', ''))
    problems = []
    if not photos:
        problems.append('there is no photo in the Photo box (drag the file into it)')
    if len(re.findall(r'^\s*[-*]\s*\[[xX]\]', f.get('terms', ''), re.M)) < 2:
        problems.append('both confirmations need to be ticked')
    rec = {'lat': None, 'lon': None, 'coords_from': None, 'captured': _date(f.get('captured', ''))}
    try:
        c = form_coords(f)
        if c:
            rec['lat'], rec['lon'] = c
            src = clean_text(f.get('source', ''), 40).lower()
            rec['coords_from'] = {'photo gps': 'photo GPS', 'file name': 'file name',
                                  'map click': 'map click'}.get(src, 'entered')
    except ValueError as err:
        problems.append(str(err))
        c = False
    photo_data = None
    if photos and c is None:
        # no position on the form: read the photo's own metadata (no decoding)
        try:
            photo_data = download(photos[0][0])
            meta = read_photo_meta(photo_data, photos[0][1])
        except Exception as err:                      # unreachable or too large
            print(f'  #{issue["number"]}: could not read the photo ({err})')
            meta = read_photo_meta(b'', photos[0][1])
        if 'lat' in meta:
            rec['lat'], rec['lon'], rec['coords_from'] = meta['lat'], meta['lon'], meta['coords_from']
            rec['captured'] = rec['captured'] or meta.get('captured')
        else:
            problems.append('there is no location: enter latitude and longitude, attach a photo '
                            'that carries its GPS position, or put the coordinates in its file name')
    votes = tally(issue, comments, committee)
    ver = sorted(l for l, v in votes.items() if v[0] == 'verify')
    rej = sorted(l for l, v in votes.items() if v[0] == 'reject')
    q = committee['quorum']
    if problems:
        status = 'needs-info'
    elif len(ver) >= q and len(ver) > len(rej):
        status = 'verified'
    elif len(rej) >= q and len(rej) >= len(ver):
        status = 'rejected'
    elif issue.get('state') == 'closed':
        status = 'closed'                      # withdrawn, or closed by hand
    else:
        status = 'in-review'
    author = (issue.get('user') or {}).get('login') or ''
    rec.update({
        'id': f'gh-{issue["number"]}',
        'credit': form_text(f.get('credit', ''), 60) or author,
        'notes': form_text(f.get('notes', ''), 280),
        'record': issue.get('html_url'),
        'submitted': (issue.get('created_at') or '')[:10],
    })
    return {'status': status, 'problems': problems, 'rec': rec, 'photos': photos,
            'photo_data': photo_data, 'ver': ver, 'rej': rej, 'votes': votes}


def publish_issue_photo(r, download):
    """Web copies of a verified issue's photo; fills the record's photo fields."""
    url, name = r['photos'][0]
    stem = f'{r["rec"]["id"]}-{hashlib.sha1(url.encode()).hexdigest()[:8]}'
    full, thumb = IMG / f'{stem}.jpg', IMG / f'{stem}_t.jpg'
    rec = r['rec']
    if not (full.exists() and thumb.exists()):
        data = r['photo_data'] or download(url)
        w, h = web_copies(data, stem)
        meta = read_photo_meta(data, name)
        if 'lat' in meta and rec['coords_from'] != 'photo GPS':
            km = km_between((rec['lat'], rec['lon']), (meta['lat'], meta['lon']))
            if km > MISMATCH_KM:
                rec['coords_note'] = f"the photo's own GPS is {km:.1f} km from this point"
        rec['captured'] = rec['captured'] or meta.get('captured')
    else:
        w, h = image_size(full)
    rec.update({'photo': f'img/{stem}.jpg', 'thumb': f'img/{stem}_t.jpg', 'w': w, 'h': h})


def status_comment(status, r, committee):
    q = committee['quorum']
    names = ', '.join('@' + m['login'] for m in committee['members'])
    if status == 'in-review':
        return (f'Thanks — this sighting is in the verification queue. The committee ({names}) '
                f'checks the photo; each member can reply `/verify` or `/reject <reason>`. '
                f'It goes on the map once {q} of them {"has" if q == 1 else "have"} verified it.')
    if status == 'verified':
        who = ', '.join('@' + l for l in r['ver'])
        return (f'Verified by {who}. It is on the map, where it can take a few minutes to appear: '
                f'{SITE_URL}?sighting={r["rec"]["id"]}')
    if status == 'rejected':
        who = '; '.join(f'@{l}' + (f': {r["votes"][l][1]}' if r['votes'][l][1] else '') for l in r['rej'])
        return f'Not accepted by the committee ({who}).'
    if status == 'needs-info':
        items = '\n'.join(f'- {p}' for p in r['problems'])
        return ('This report cannot be reviewed yet:\n' + items +
                '\n\nEdit the issue to fix it; it is checked again after every edit.')
    return None


def sync_issue(gh, issue, comments, r, committee):
    """Labels, one comment per change of status, and closing when decided."""
    n, status = issue['number'], r['status']
    have = {l['name'] for l in issue.get('labels', [])}
    if LABEL_MAIN not in have:
        gh.add_labels(n, [LABEL_MAIN])
    if status == 'closed':
        return
    for s in STATUS_LABELS:
        if s != status and s in have:
            gh.remove_label(n, s)
    if status not in have:
        gh.add_labels(n, [status])
    key = status
    if r['problems']:
        key += ':' + hashlib.sha1('|'.join(r['problems']).encode()).hexdigest()[:8]
    last = None
    for c in comments:
        if (c.get('user') or {}).get('login') == BOT and MARK in (c.get('body') or ''):
            m = re.search(re.escape(MARK) + r'([\w:\-]+) -->', c['body'])
            last = m.group(1) if m else last
    if last != key:
        text = status_comment(status, r, committee)
        if text:
            gh.comment(n, f'{text}\n\n{MARK}{key} -->')
        if status == 'rejected':
            # a rejected photo the upload service stored is taken off its branch
            for url, _ in r['photos']:
                p = upload_path(url)
                if p:
                    try:
                        gh.delete_upload(p)
                    except Exception as err:
                        print(f'  #{n}: could not remove {p} ({err})')
    if issue.get('state') == 'open' and status in ('verified', 'rejected'):
        gh.close(n, 'completed' if status == 'verified' else 'not_planned')


# ---------------------------------------------------------------- inbox

def author_of(path):
    try:
        out = subprocess.run(['git', 'log', '--diff-filter=A', '--format=%an', '-1', '--', str(path)],
                             cwd=SITE, capture_output=True, text=True, timeout=30).stdout.strip()
        return out or None
    except Exception:
        return None


def next_direct_id(direct):
    nums = [int(m.group(1)) for r in direct for m in [re.fullmatch(r'c-(\d+)', r.get('id', ''))] if m]
    return f'c-{(max(nums) + 1) if nums else 1:04d}'


def process_inbox(direct, committee, actor, credit, today):
    files = sorted(p for p in INBOX.glob('*') if p.is_file() and p.suffix.lower() in PHOTO_EXT)
    if not files:
        return []
    if (actor or '').lower() not in committee['by_login']:
        print(f'inbox: {len(files)} photo(s) left in place; {actor or "nobody"} is not on the committee')
        return []
    added = []
    for p in files:
        data = p.read_bytes()
        meta = read_photo_meta(data, p.name)
        if 'lat' not in meta:
            print(f'inbox: {p.name} left in place: no GPS in the photo and no coordinates in its name')
            continue
        rid = next_direct_id(direct)
        w, h = web_copies(data, rid)
        rec = {'id': rid, 'lat': meta['lat'], 'lon': meta['lon'], 'captured': meta.get('captured'),
               'credit': credit or author_of(p) or member_name(committee, actor),
               'coords_from': meta['coords_from'], 'source_file': p.name,
               'verified_by': [member_name(committee, actor)], 'verified_on': today,
               'photo': f'img/{rid}.jpg', 'thumb': f'img/{rid}_t.jpg', 'w': w, 'h': h}
        direct.append(rec)
        p.unlink()
        added.append(rec)
        print(f'inbox: {p.name} -> {rid} at {rec["lat"]}, {rec["lon"]} ({rec["coords_from"]})')
    return added


# ---------------------------------------------------------------- build

PUBLIC_KEYS = ['id', 'lat', 'lon', 'captured', 'credit', 'coords_from', 'coords_note', 'photo',
               'thumb', 'w', 'h', 'verified_by', 'verified_on', 'via', 'record', 'notes']
QUEUE_KEYS = ['id', 'lat', 'lon', 'captured', 'credit', 'coords_from', 'submitted', 'votes', 'record']


def pick(rec, keys):
    return {k: rec[k] for k in keys if rec.get(k) not in (None, '', [])}


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--repo', default=os.environ.get('GITHUB_REPOSITORY', 'anglil/anglil.github.io'))
    ap.add_argument('--actor', default=os.environ.get('GITHUB_ACTOR', ''))
    ap.add_argument('--credit', default='', help='credit for inbox photos (default: commit author)')
    ap.add_argument('--offline', action='store_true', help='no GitHub: inbox and committee records only')
    ap.add_argument('--no-inbox', action='store_true',
                    help='leave sightings/inbox alone (issue events: the actor there only commented)')
    ap.add_argument('--today', default=dt.datetime.now(dt.timezone.utc).date().isoformat())
    args = ap.parse_args()
    global REPO
    REPO = args.repo

    committee = load_committee()
    direct = json.loads(DIRECT.read_text()) if DIRECT.exists() else []
    old = json.loads(OUT.read_text()) if OUT.exists() else {}

    added = [] if args.no_inbox else process_inbox(direct, committee, args.actor, args.credit, args.today)
    if added:
        DIRECT.write_text(json.dumps(direct, indent=1, ensure_ascii=False) + '\n')

    verified = [dict(pick(r, PUBLIC_KEYS), via='committee') for r in direct]
    queue = []
    if args.offline:
        verified += [r for r in old.get('verified', []) if r.get('via') == 'issue']
        queue = old.get('queue', [])
    else:
        token = os.environ.get('GITHUB_TOKEN')
        if not token:
            sys.exit('GITHUB_TOKEN is not set (use --offline to skip GitHub)')
        gh = GitHub(args.repo, token)
        gh.ensure_label(LABEL_MAIN, *LABEL_MAIN_STYLE)
        for name, (color, desc) in {**STATUS_LABELS, **COMMITTEE_LABELS}.items():
            gh.ensure_label(name, color, desc)
        event = {}
        if os.environ.get('GITHUB_EVENT_PATH') and os.path.exists(os.environ['GITHUB_EVENT_PATH']):
            event = json.loads(Path(os.environ['GITHUB_EVENT_PATH']).read_text())
        ev_issue = event.get('issue')
        # the chair's decisions on committee issues come first, so this run's
        # votes on sightings already count for a newly approved member
        if process_committee(gh, committee, args.today,
                             [ev_issue] if ev_issue and 'pull_request' not in ev_issue else []):
            save_committee(committee)
            committee = load_committee()
            print(f'committee: {", ".join(m["login"] for m in committee["members"])}')
        issues = {i['number']: i for i in gh.issues()}
        if ev_issue and 'pull_request' not in ev_issue and ev_issue['number'] not in issues:
            if looks_like_sighting(ev_issue):       # the form's label did not exist yet
                issues[ev_issue['number']] = gh.issue(ev_issue['number'])
        for n in sorted(issues):
            issue = issues[n]
            comments = gh.comments(n)
            r = review(issue, comments, committee, gh.download)
            print(f'#{n}: {r["status"]}' + (f' ({"; ".join(r["problems"])})' if r['problems'] else ''))
            if r['status'] == 'verified':
                try:
                    publish_issue_photo(r, gh.download)
                except Exception as err:
                    print(f'  #{n}: photo could not be published ({err}); left in the queue')
                    r['status'] = 'in-review'
            sync_issue(gh, issue, comments, r, committee)
            rec = r['rec']
            if r['status'] == 'verified':
                rec['verified_by'] = [member_name(committee, l) for l in r['ver']]
                rec['verified_on'] = max((r['votes'][l][2] for l in r['ver']), default=args.today)
                verified.append(dict(pick(rec, PUBLIC_KEYS), via='issue'))
            elif r['status'] == 'in-review':
                rec['votes'] = {'verify': len(r['ver']), 'reject': len(r['rej']),
                                'needed': committee['quorum']}
                queue.append(pick(rec, QUEUE_KEYS))

    verified.sort(key=lambda r: (r.get('via') != 'committee', r['id']))
    queue.sort(key=lambda r: r['id'])
    out = {'schema': 1,
           'committee': {'chair': committee['chair'],
                         'members': [{k: v for k, v in (('login', m['login']), ('name', m.get('name') or m['login']),
                                                        ('bio', m.get('bio')), ('since', m.get('since'))) if v}
                                     for m in committee['members']],
                         'quorum': committee['quorum']},
           'form': f'https://github.com/{args.repo}/issues/new?template=coconut-sighting.yml',
           'verified': verified, 'queue': queue}
    text = json.dumps(out, indent=1, ensure_ascii=False) + '\n'
    if not OUT.exists() or OUT.read_text() != text:
        OUT.write_text(text)
        print(f'wrote {OUT.name}: {len(verified)} verified, {len(queue)} in the queue')
    else:
        print(f'{OUT.name} unchanged: {len(verified)} verified, {len(queue)} in the queue')

    # photos no record points at any more (an edited or withdrawn issue)
    keep = {Path(r[k]).name for r in verified for k in ('photo', 'thumb') if r.get(k)}
    for p in IMG.glob('*.jpg') if IMG.exists() else []:
        if re.fullmatch(r'(c-\d+|gh-\d+-[0-9a-f]{8})(_t)?\.jpg', p.name) and p.name not in keep:
            p.unlink()
            print(f'removed unreferenced {p.name}')


if __name__ == '__main__':
    main()
