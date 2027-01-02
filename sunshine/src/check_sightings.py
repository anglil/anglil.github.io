#!/usr/bin/env python3
"""Offline checks for sightings.py and the page's photo-metadata reader.

Builds its own fixtures (a JPEG, an HEIC container in three iloc layouts, a
PNG and a WebP, each carrying a known GPS position), so nothing here needs
the network or a real phone photo. Then replays a committee review against a
fake GitHub: an unlabelled first report, a non-member's /verify, a member's
/verify, a report with no photo, a rejection, re-runs that must not comment
twice, and an inbox photo.

    python3 sunshine/src/check_sightings.py [--photo some.jpg]

With node on the PATH it also runs the same fixtures through the reader in
index.html, so the page and the pipeline must agree on every file.
"""
import argparse
import io
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import sightings as S  # noqa: E402

LAT, LON, DAY = -13.129858, -76.363669, '2026-07-25'
fails = []


def check(cond, what):
    if not cond:
        fails.append(what)
        print('FAIL', what)


# ------------------------------------------------------------ fixtures

def dms(v):
    v = abs(v)
    d = int(v)
    m = int((v - d) * 60)
    s = (v - d - m / 60) * 3600
    return [(d, 1), (m, 1), (round(s * 10000), 10000)]


def make_tiff(lat, lon, gps_date=None, original=None, little=False):
    """A minimal Exif TIFF: IFD0 -> GPS IFD (+ Exif IFD when `original`)."""
    e = '<' if little else '>'
    entries0 = []            # (tag, type, count, payload bytes)
    gps = [(1, 2, 2, (b'S' if lat < 0 else b'N') + b'\0'),
           (2, 5, 3, b''.join(struct.pack(e + 'II', *r) for r in dms(lat))),
           (3, 2, 2, (b'W' if lon < 0 else b'E') + b'\0'),
           (4, 5, 3, b''.join(struct.pack(e + 'II', *r) for r in dms(lon)))]
    if gps_date:
        gps.append((29, 2, 11, gps_date.replace('-', ':').encode() + b'\0'))
    exif = [(0x9003, 2, 20, original.encode() + b'\0')] if original else []

    def ifd_size(ents):
        return 2 + 12 * len(ents) + 4

    off0 = 8
    n0 = 1 + (1 if exif else 0)
    off_gps = off0 + 2 + 12 * n0 + 4
    off_exif = off_gps + ifd_size(gps) + sum(len(p) for _, _, _, p in gps if len(p) > 4)
    entries0.append((0x8825, 4, 1, struct.pack(e + 'I', off_gps)))
    if exif:
        entries0.append((0x8769, 4, 1, struct.pack(e + 'I', off_exif)))

    def write_ifd(ents, at):
        data_at = at + ifd_size(ents)
        head, data = struct.pack(e + 'H', len(ents)), b''
        for tag, typ, count, payload in ents:
            if len(payload) <= 4:
                head += struct.pack(e + 'HHI', tag, typ, count) + payload.ljust(4, b'\0')
            else:
                head += struct.pack(e + 'HHII', tag, typ, count, data_at + len(data))
                data += payload
        return head + struct.pack(e + 'I', 0) + data

    out = (b'II' if little else b'MM') + struct.pack(e + 'HI', 42, off0)
    out += write_ifd(entries0, off0)
    assert len(out) == off_gps
    out += write_ifd(gps, off_gps)
    if exif:
        assert len(out) == off_exif
        out += write_ifd(exif, off_exif)
    return out


def tiny_jpeg():
    from PIL import Image
    b = io.BytesIO()
    Image.new('RGB', (64, 48), (70, 140, 60)).save(b, 'JPEG')
    return b.getvalue()


def jpeg_with(tiff):
    j = tiny_jpeg()
    seg = b'Exif\0\0' + tiff
    return j[:2] + b'\xff\xe1' + struct.pack('>H', len(seg) + 2) + seg + j[2:]


def box(typ, payload):
    return struct.pack('>I', 8 + len(payload)) + typ + payload


def fullbox(typ, ver, payload):
    return box(typ, bytes([ver, 0, 0, 0]) + payload)


def heic_with(tiff, iloc_version=1, use_idat=False):
    item = struct.pack('>I', 6) + b'Exif\0\0' + tiff
    pixels = b'\x00\x00\x00\x01fake-hevc-pixels' * 4
    ftyp = box(b'ftyp', b'heic' + struct.pack('>I', 0) + b'mif1heic')
    hdlr = fullbox(b'hdlr', 0, struct.pack('>I', 0) + b'pict' + b'\0' * 12 + b'\0')
    pitm = fullbox(b'pitm', 0, struct.pack('>H', 1))
    infe1 = fullbox(b'infe', 2, struct.pack('>HH', 1, 0) + b'hvc1' + b'\0')
    infe2 = fullbox(b'infe', 2, struct.pack('>HH', 2, 0) + b'Exif' + b'\0')
    iinf = fullbox(b'iinf', 0, struct.pack('>H', 2) + infe1 + infe2)

    def iloc(off1, off2, method2):
        v = iloc_version
        body = bytes([0x44, 0x00])                      # offset 4, length 4, base 0, index 0
        body += struct.pack('>H' if v < 2 else '>I', 2)
        for iid, off, ln, meth in ((1, off1, len(pixels), 0), (2, off2, len(item), method2)):
            body += struct.pack('>H' if v < 2 else '>I', iid)
            if v in (1, 2):
                body += struct.pack('>H', meth)
            body += struct.pack('>HH', 0, 1) + struct.pack('>II', off, ln)
        return fullbox(b'iloc', v, body)

    idat = box(b'idat', item) if use_idat else b''
    # offsets depend on the meta box's size, which does not depend on them
    probe = fullbox(b'meta', 0, hdlr + pitm + iinf + iloc(0, 0, 0) + idat)
    mdat_start = len(ftyp) + len(probe) + 8
    off1 = mdat_start
    off2 = 0 if use_idat else mdat_start + len(pixels)
    if use_idat and iloc_version == 0:
        raise ValueError('idat needs iloc version 1 or 2')
    meta = fullbox(b'meta', 0, hdlr + pitm + iinf + iloc(off1, off2, 1 if use_idat else 0) + idat)
    assert len(meta) == len(probe)
    mdat = box(b'mdat', pixels + (b'' if use_idat else item))
    return ftyp + meta + mdat


def png_with(tiff):
    import zlib
    from PIL import Image
    b = io.BytesIO()
    Image.new('RGB', (8, 8), (10, 20, 30)).save(b, 'PNG')
    raw = b.getvalue()
    chunk = struct.pack('>I', len(tiff)) + b'eXIf' + tiff
    chunk += struct.pack('>I', zlib.crc32(b'eXIf' + tiff) & 0xffffffff)
    iend = raw.rfind(b'IEND') - 4
    return raw[:iend] + chunk + raw[iend:]


def webp_with(tiff):
    data = b'Exif\0\0' + tiff
    vp8 = b'VP8L' + struct.pack('<I', 5) + b'\x2f\x00\x00\x00\x00' + b'\0'
    exif = b'EXIF' + struct.pack('<I', len(data)) + data + (b'\0' if len(data) & 1 else b'')
    body = b'WEBP' + vp8 + exif
    return b'RIFF' + struct.pack('<I', len(body)) + body


def fixtures():
    big = make_tiff(LAT, LON, gps_date=DAY)
    little = make_tiff(LAT, LON, gps_date=DAY, original='2026:07:24 18:02:11', little=True)
    return {
        'jpeg_gps.jpg': (jpeg_with(big), (LAT, LON, DAY, 'photo GPS')),
        'jpeg_le_original.jpg': (jpeg_with(little), (LAT, LON, '2026-07-24', 'photo GPS')),
        'heic_v1.heic': (heic_with(big, 1), (LAT, LON, DAY, 'photo GPS')),
        'heic_v0.heic': (heic_with(big, 0), (LAT, LON, DAY, 'photo GPS')),
        'heic_idat_v2.heic': (heic_with(little, 2, use_idat=True), (LAT, LON, '2026-07-24', 'photo GPS')),
        'png_gps.png': (png_with(big), (LAT, LON, DAY, 'photo GPS')),
        'webp_gps.webp': (webp_with(big), (LAT, LON, DAY, 'photo GPS')),
        'coconut_obs3_-13.129858_-76.363669.jpg': (tiny_jpeg(), (LAT, LON, None, 'file name')),
        'no_location.jpg': (tiny_jpeg(), (None, None, None, None)),
        'truncated.heic': (heic_with(big, 1)[:120], (None, None, None, None)),
    }


def check_reader(fx, photo):
    for name, (data, (lat, lon, day, src)) in fx.items():
        m = S.read_photo_meta(data, name)
        check(m.get('lat') == lat and m.get('lon') == lon, f'{name}: position {m.get("lat")}, {m.get("lon")}')
        check(m.get('captured') == day, f'{name}: date {m.get("captured")} != {day}')
        check(m.get('coords_from') == src, f'{name}: source {m.get("coords_from")} != {src}')
    if photo:
        m = S.read_photo_meta(Path(photo).read_bytes(), '')
        print(f'--photo {Path(photo).name}: {m}')
        check('lat' in m, f'--photo: no GPS read from {photo}')
    check(S.coords_from_name('IMG_2024.08.15.jpg') is None, 'a dotted date read as coordinates')
    check(S.coords_from_name('palm 25.761681, -80.191788.heic') == (25.761681, -80.191788),
          'comma-separated coordinates in a file name')
    for s, want in (('-13.129858', -13.129858), ('13.129858 S', -13.129858), ('13,5', 13.5),
                    ('76.36°W', -76.36)):
        axis = 'longitude' if 'W' in s else 'latitude'
        check(S.parse_coord(s, axis) == want, f'parse_coord({s!r}) = {S.parse_coord(s, axis)}')
    for bad in ('91', 'abc', '12 E'):
        try:
            S.parse_coord(bad, 'latitude')
            check(False, f'parse_coord accepted {bad!r}')
        except ValueError:
            pass
    check(S.form_coords({'latitude': '-13.1, -76.3'}) == (-13.1, -76.3), 'both coordinates pasted in one box')


def check_page_reader(fx, tmp):
    """The page's reader (index.html) must agree with the pipeline's."""
    if not shutil.which('node'):
        print('node not found: page reader not checked')
        return
    html = (HERE.parent / 'index.html').read_text()
    a, b = html.find('// ---- photo metadata: begin'), html.find('// ---- photo metadata: end')
    if a < 0 or b < 0:
        check(False, 'photo metadata markers not found in index.html')
        return
    for name, (data, _) in fx.items():
        (tmp / name).write_bytes(data)
    harness = tmp / 'reader.js'
    harness.write_text(html[a:b] + '''
const fs=require('fs'),path=require('path'),out={};
for(const f of fs.readdirSync(process.argv[2])){
  if(f.endsWith('.js'))continue;
  const u8=new Uint8Array(fs.readFileSync(path.join(process.argv[2],f)));
  out[f]=readPhotoMeta(u8,f);
}
console.log(JSON.stringify(out));
''')
    res = subprocess.run(['node', str(harness), str(tmp)], capture_output=True, text=True, timeout=60)
    if res.returncode:
        check(False, 'page reader threw: ' + res.stderr.strip()[-300:])
        return
    got = json.loads(res.stdout)
    for name, (data, (lat, lon, day, src)) in fx.items():
        m = got.get(name, {})
        check(m.get('lat') == lat and m.get('lon') == lon and m.get('captured') == day
              and m.get('coords_from') == src, f'page reader, {name}: {m}')


# ------------------------------------------------------------ fake GitHub

class FakeGitHub:
    def __init__(self, issues, comments, files):
        self.issues_ = issues
        self.comments_ = comments
        self.files = files
        self.labels = set()
        self.calls = []

    def issues(self, label=None):
        label = label or S.LABEL_MAIN
        return [i for i in self.issues_.values() if label in {l['name'] for l in i['labels']}]

    def issue(self, n):
        return self.issues_[n]

    def comments(self, n):
        return list(self.comments_.get(n, []))

    def ensure_label(self, name, color, desc):
        self.labels.add(name)

    def add_labels(self, n, names):
        self.calls.append(('label+', n, tuple(names)))
        for x in names:
            self.issues_[n]['labels'].append({'name': x})

    def remove_label(self, n, name):
        self.calls.append(('label-', n, name))
        self.issues_[n]['labels'] = [l for l in self.issues_[n]['labels'] if l['name'] != name]

    def comment(self, n, body):
        self.calls.append(('comment', n, body))
        self.comments_.setdefault(n, []).append(
            {'user': {'login': S.BOT}, 'body': body, 'created_at': '2027-01-02T00:00:00Z'})

    def close(self, n, reason):
        self.calls.append(('close', n, reason))
        self.issues_[n]['state'] = 'closed'

    def delete_upload(self, path):
        self.calls.append(('delete', path))

    def download(self, url):
        return self.files[url]


def form_body(photo_md, lat='', lon='', source='', credit='', ticks=2):
    def sec(label, v):
        return f'### {label}\n\n{v or "_No response_"}\n\n'
    terms = '\n'.join(['- [X] planted', '- [X] licence'][:ticks] + ['- [ ] x'] * (2 - ticks))
    return (sec('Photo', photo_md) + sec('Latitude', lat) + sec('Longitude', lon) +
            sec('Date taken', '') + sec('Where the coordinates came from', source) +
            sec('Credit', credit) + sec('Notes', '<!-- hidden --> a row of six palms') +
            sec('Confirmations', terms))


def issue(n, body, user='visitor', labels=(), title='Coconut sighting'):
    return {'number': n, 'title': title, 'body': body, 'state': 'open', 'user': {'login': user},
            'labels': [{'name': x} for x in labels], 'created_at': '2027-01-02T10:00:00Z',
            'html_url': f'https://github.com/anglil/anglil.github.io/issues/{n}'}


def vote(login, text, day='2027-01-03'):
    return {'user': {'login': login}, 'body': text, 'created_at': f'{day}T09:00:00Z'}


def check_pipeline(fx, tmp):
    db = tmp / 'db'
    (db / 'inbox').mkdir(parents=True)
    (db / 'committee.json').write_text(json.dumps({
        'members': [{'login': 'anglil', 'name': 'Angli Liu'}, {'login': 'second', 'name': 'Second M'}],
        'quorum': 1, 'allow_self_verify': False}))
    (db / 'direct.json').write_text('[]\n')
    for k, v in dict(DB=db, IMG=db / 'img', INBOX=db / 'inbox', OUT=db / 'sightings.json',
                     DIRECT=db / 'direct.json', COMMITTEE=db / 'committee.json').items():
        setattr(S, k, v)

    gps_jpeg = fx['jpeg_gps.jpg'][0]
    url1 = 'https://github.com/user-attachments/assets/11111111-aaaa'
    url3 = 'https://github.com/user-attachments/assets/33333333-cccc'
    files = {url1: gps_jpeg, url3: fx['coconut_obs3_-13.129858_-76.363669.jpg'][0]}
    issues = {
        # no label (the form's label did not exist yet), no coordinates: the
        # position has to come from the photo's GPS
        1: issue(1, form_body(f'<img width="64" height="48" alt="IMG_0001" src="{url1}" />')),
        # no photo at all
        2: issue(2, form_body('', lat='10', lon='20'), labels=[S.LABEL_MAIN]),
        # coordinates from the attachment's file name; rejected
        3: issue(3, form_body(f'![coconut_obs3_-13.129858_-76.363669]({url3})'), labels=[S.LABEL_MAIN]),
        # a submission from a committee member, who may not verify it alone
        4: issue(4, form_body(f'![x]({url1})', lat='-13.2', lon='-76.4', source='map click'),
                 user='anglil', labels=[S.LABEL_MAIN]),
        # an ordinary issue that is not a sighting
        5: issue(5, 'Fix the legend', title='Legend typo'),
    }
    comments = {1: [vote('visitor', '/verify'), vote('stranger', '/verify')],
                3: [vote('second', '/reject looks like a date palm')],
                4: [vote('anglil', '/verify')]}
    gh = FakeGitHub(issues, comments, files)

    def run(event_issue=None, actor='', offline=False):
        ev = tmp / 'event.json'
        ev.write_text(json.dumps({'issue': event_issue} if event_issue else {}))
        os.environ['GITHUB_EVENT_PATH'] = str(ev)
        os.environ['GITHUB_TOKEN'] = 'x'
        S.GitHub = lambda repo, token: gh
        argv = ['sightings.py', '--repo', 'anglil/anglil.github.io', '--today', '2027-01-03']
        argv += ['--actor', actor] if actor else []
        argv += ['--offline'] if offline else []
        sys.argv = argv
        S.main()
        return json.loads((db / 'sightings.json').read_text())

    out = run(event_issue=issues[1])
    q = {r['id']: r for r in out['queue']}
    check(S.LABEL_MAIN in {l['name'] for l in issues[1]['labels']}, '#1: label not added to the first report')
    check('gh-1' in q and q['gh-1']['coords_from'] == 'photo GPS' and q['gh-1']['lat'] == LAT,
          f'#1: not queued from the photo GPS: {q.get("gh-1")}')
    check(q['gh-1']['votes'] == {'verify': 0, 'reject': 0, 'needed': 1},
          f'#1: the submitter or a non-member was counted: {q["gh-1"]["votes"]}')
    check('gh-2' not in q and any(c[0] == 'comment' and c[1] == 2 and 'no photo' in c[2] for c in gh.calls),
          '#2: a report without a photo was not sent back')
    check(issues[3]['state'] == 'closed' and 'gh-3' not in q, '#3: the rejection did not close it')
    check('gh-4' in q, '#4: self-verification counted while allow_self_verify is false')
    check(5 not in [c[1] for c in gh.calls], '#5: an unrelated issue was touched')
    check(out['verified'] == [], f'nothing should be verified yet: {out["verified"]}')
    n_comments = sum(c[0] == 'comment' for c in gh.calls)

    comments[1].append(vote('anglil', '/verify', '2027-01-04'))
    out = run()
    v = {r['id']: r for r in out['verified']}
    check('gh-1' in v and v['gh-1']['verified_by'] == ['Angli Liu'] and v['gh-1']['verified_on'] == '2027-01-04',
          f'#1: not verified by the member: {v.get("gh-1")}')
    rec = v.get('gh-1', {})
    check(rec.get('photo', '').startswith('img/gh-1-') and (db / rec.get('photo', 'x')).exists()
          and (db / rec.get('thumb', 'x')).exists(), '#1: web copies missing')
    if rec.get('photo'):
        from PIL import Image
        with Image.open(db / rec['photo']) as im:
            check(not im.getexif() and 'icc_profile' not in im.info, '#1: metadata left in the web copy')
        check(S.read_photo_meta((db / rec['photo']).read_bytes()).get('lat') is None,
              '#1: GPS readable from the published copy')
    check(rec.get('notes') == 'a row of six palms', f'#1: notes not cleaned: {rec.get("notes")!r}')
    check(issues[1]['state'] == 'closed', '#1: not closed after verification')
    check(any(c[0] == 'comment' and c[1] == 1 and '?sighting=gh-1' in c[2] for c in gh.calls),
          '#1: no link to the map in the verification comment')

    before = len(gh.calls)
    out2 = run()
    check(out2 == out, 're-run changed the database')
    check(len(gh.calls) == before, f're-run repeated actions: {gh.calls[before:]}')

    # a second member un-verifies nothing, but withdrawing the only verify does
    comments[1].append(vote('anglil', '/reject wrong photo', '2027-01-05'))
    out3 = run()
    check(not any(r['id'] == 'gh-1' for r in out3['verified']), '#1: still on the map after the reject')
    check(not list((db / 'img').glob('gh-1-*')), '#1: photo not removed after the reject')

    # inbox: a committee member's push publishes; anyone else's does not
    (db / 'inbox' / 'IMG_4501.heic').write_bytes(fx['heic_v1.heic'][0])
    (db / 'inbox' / 'unplaced.jpg').write_bytes(fx['no_location.jpg'][0])
    run(actor='stranger', offline=True)
    check((db / 'inbox' / 'IMG_4501.heic').exists(), 'inbox: a non-member push was published')
    check(n_comments >= 3, 'expected status comments on the first run')


def check_uploads(fx, tmp):
    """Reports filed by the upload service: your account files them, the photo
    lives on the uploads branch, and a rejected one is taken off it."""
    db = tmp / 'db_up'
    db.mkdir()
    (db / 'committee.json').write_text(json.dumps({
        'members': [{'login': 'anglil', 'name': 'Angli Liu'}, {'login': 'second', 'name': 'Second M'}],
        'quorum': 1, 'allow_self_verify': False}))
    (db / 'direct.json').write_text('[]\n')
    for k, v in dict(DB=db, IMG=db / 'img', INBOX=db / 'inbox', OUT=db / 'sightings.json',
                     DIRECT=db / 'direct.json', COMMITTEE=db / 'committee.json').items():
        setattr(S, k, v)
    raw = 'https://raw.githubusercontent.com/anglil/anglil.github.io/sighting-uploads/uploads/2027/'
    mark = '\n<!-- coconut-sightings:upload v1 visitor:0123456789ab -->\n'
    body = lambda pid, credit: ('_Sent from the upload form on the map._\n\n' +
        form_body(f'![{pid}]({raw}{pid}.jpg)', lat='-13.129858', lon='-76.363669', source='photo GPS',
                  credit=credit) + mark)
    issues = {
        10: issue(10, body('20270102-aaaa0001', 'J\\. Smith'), user='anglil', labels=[S.LABEL_MAIN],
                  title='Coconut sighting at -13.12986, -76.36367'),
        11: issue(11, body('20270102-aaaa0002', 'Anonymous'), user='anglil', labels=[S.LABEL_MAIN],
                  title='Coconut sighting at -13.12986, -76.36367'),
        # the same marker on a report from someone else does not make a photo
        # on another repository acceptable
        12: issue(12, form_body('![x](https://raw.githubusercontent.com/other/repo/sighting-uploads/uploads/x.jpg)',
                                lat='1', lon='2') + mark, labels=[S.LABEL_MAIN]),
    }
    comments = {10: [vote('anglil', '/verify')], 11: [vote('second', '/reject blurry, not a coconut')]}
    files = {f'{raw}20270102-aaaa0001.jpg': fx['jpeg_gps.jpg'][0], f'{raw}20270102-aaaa0002.jpg': fx['jpeg_gps.jpg'][0]}
    gh = FakeGitHub(issues, comments, files)
    os.environ['GITHUB_EVENT_PATH'] = str(tmp / 'none.json')
    S.GitHub = lambda repo, token: gh
    sys.argv = ['sightings.py', '--repo', 'anglil/anglil.github.io', '--today', '2027-01-03', '--no-inbox']
    S.main()
    out = json.loads((db / 'sightings.json').read_text())
    v = {r['id']: r for r in out['verified']}
    check('gh-10' in v, "an upload filed under the committee member's account could not be verified by them")
    check(v.get('gh-10', {}).get('credit') == 'J. Smith', f'credit escaping not undone: {v.get("gh-10", {}).get("credit")!r}')
    check((db / v.get('gh-10', {}).get('photo', 'x')).exists(), 'upload photo not published')
    check(('delete', 'uploads/2027/20270102-aaaa0002.jpg') in gh.calls, 'rejected upload photo not removed')
    check(not any(c[0] == 'delete' and 'aaaa0001' in c[1] for c in gh.calls), 'a verified upload was removed')
    check(any(c[0] == 'comment' and c[1] == 12 and 'no photo' in c[2] for c in gh.calls),
          'a photo on another repository was accepted')
    before = len(gh.calls)
    S.main()
    check(len(gh.calls) == before, f'uploads: re-run repeated actions {gh.calls[before:]}')


def committee_body(name, login, about):
    return ('_Sent from the Committee panel on the map._\n\n'
            f'### Name\n\n{name}\n\n### GitHub username\n\n{login}\n\n### About\n\n{about}\n\n'
            '### Email\n\nKept privately by the upload service; only the chair can see it.\n\n'
            '<!-- coconut-sightings:committee v1 visitor:0123456789ab -->\n')


def removal_body(member, reason):
    return ('_Sent from the Committee panel on the map._\n\n'
            f'### Member\n\n{member}\n\n### Reason\n\n{reason}\n\n### Requested by\n\nA Visitor\n\n'
            '<!-- coconut-sightings:committee v1 visitor:0123456789ab -->\n')


def check_committee(fx, tmp):
    """Only the chair's /approve or /decline changes the committee."""
    db = tmp / 'db_cm'
    db.mkdir()
    (db / 'committee.json').write_text(json.dumps({
        'chair': 'anglil',
        'members': [{'login': 'anglil', 'name': 'Angli Liu', 'since': '2027-01-01'},
                    {'login': 'second', 'name': 'Second M', 'bio': 'b', 'since': '2027-01-01'}],
        'quorum': 1, 'allow_self_verify': False, 'about': 'x'}))
    (db / 'direct.json').write_text('[]\n')
    for k, v in dict(DB=db, IMG=db / 'img', INBOX=db / 'inbox', OUT=db / 'sightings.json',
                     DIRECT=db / 'direct.json', COMMITTEE=db / 'committee.json').items():
        setattr(S, k, v)
    A, R = 'committee-application', 'committee-removal'
    ci = lambda n, title, body, labels=(): issue(n, body, user='anglil', labels=list(labels), title=title)
    url = 'https://github.com/user-attachments/assets/44444444-dddd'
    issues = {
        20: ci(20, 'Committee application: Jane Doe', committee_body('Jane Doe', 'jane\\-doe',
               'Palm nerd in Florida \\(Miami\\), @\u200bsomeone'), [A]),
        21: ci(21, 'Committee application: Pending P', committee_body('Pending P', 'pending-p', 'I like palms a lot'), [A]),
        22: ci(22, 'Committee application: No Thanks', committee_body('No Thanks', 'nothanks', 'Spam spam spam'), [A]),
        23: ci(23, 'Committee removal request: second', removal_body('second', 'inactive for a year'), [R]),
        24: ci(24, 'Committee removal request: anglil', removal_body('anglil', 'I want to be chair'), [R]),
        25: ci(25, 'Committee application: Late Label', committee_body('Late Label', 'late-label', 'Filed before labels')),
        26: ci(26, 'Committee application: Broken', committee_body('Broken', 'bad_login!', 'Has a bad login'), [A]),
        27: ci(27, 'Committee application: Angli Liu', committee_body('Angli Liu', 'anglil',
               'Independent researcher mapping where coconut palms survive'), [A]),
        # a sighting the new member verifies in the same run that approves them
        30: issue(30, form_body(f'![x]({url})', lat='-13.2', lon='-76.4', source='map click'),
                  user='visitor', labels=[S.LABEL_MAIN]),
    }
    comments = {
        20: [vote('second', '/approve'), vote('anglil', '/approve', '2027-01-03')],
        22: [vote('anglil', '/decline not a real person')],
        23: [vote('anglil', '/approve')], 24: [vote('anglil', '/approve')],
        26: [vote('anglil', '/approve')], 27: [vote('anglil', '/approve')],
        30: [vote('jane-doe', '/verify', '2027-01-03')],
    }
    gh = FakeGitHub(issues, comments, {url: fx['jpeg_gps.jpg'][0]})
    ev = tmp / 'event_cm.json'
    ev.write_text(json.dumps({'issue': issues[25]}))
    os.environ['GITHUB_EVENT_PATH'] = str(ev)
    S.GitHub = lambda repo, token: gh
    sys.argv = ['sightings.py', '--repo', 'anglil/anglil.github.io', '--today', '2027-01-03', '--no-inbox']
    S.main()
    cm = json.loads((db / 'committee.json').read_text())
    by = {m['login']: m for m in cm['members']}
    check(cm['chair'] == 'anglil' and cm['about'] == 'x', 'committee.json lost its chair or other fields')
    check(by.get('jane-doe') == {'login': 'jane-doe', 'name': 'Jane Doe',
                                 'bio': 'Palm nerd in Florida (Miami), @\u200bsomeone', 'since': '2027-01-03'},
          f'the chair-approved application was not applied: {by.get("jane-doe")}')
    check('second' not in by, 'the chair-approved removal was not applied')
    check('anglil' in by and by['anglil'].get('bio', '').startswith('Independent researcher'),
          "the chair's own profile was not updated")
    check('nothanks' not in by and 'pending-p' not in by and 'late-label' not in by,
          'a declined, pending or unlabelled application was applied')
    check(not any(m['login'].startswith('bad') for m in cm['members']), 'an invalid login was added')
    closed = {n: (issues[n]['state'], sorted(l['name'] for l in issues[n]['labels'])) for n in issues}
    check(closed[20] == ('closed', ['approved', A]), f'#20 {closed[20]}')
    check(closed[22] == ('closed', [A, 'declined']), f'#22 {closed[22]}')
    check(closed[24] == ('closed', [R, 'declined']), f'#24: the chair was removable {closed[24]}')
    check(closed[21][0] == 'open' and closed[26][0] == 'open', 'a pending or invalid application was closed')
    check(A in closed[25][1], '#25: label not added to an application filed before the label existed')
    check(any(c[0] == 'comment' and c[1] == 20 and '@jane-doe' in c[2] for c in gh.calls),
          'the new member was not welcomed')
    out = json.loads((db / 'sightings.json').read_text())
    check(out['committee']['chair'] == 'anglil' and any(m['login'] == 'jane-doe' and m.get('bio')
          for m in out['committee']['members']), 'committee (with bios) not published in sightings.json')
    check(any(r['id'] == 'gh-30' for r in out['verified']), "the new member's vote did not count in the same run")
    check(not any('email' in json.dumps(m).lower() for m in out['committee']['members']), 'an email was published')
    before = len(gh.calls)
    S.main()
    check(len(gh.calls) == before, f'committee: re-run repeated actions {gh.calls[before:]}')
    check(sum(c[0] == 'comment' and c[1] == 26 for c in gh.calls) == 1, '#26: invalid notice repeated')


def check_inbox_jpeg(fx, tmp):
    """The HEIC fixture has no decodable pixels, so publish a JPEG instead."""
    db = S.DB
    (db / 'inbox' / 'IMG_4501.heic').unlink()
    (db / 'inbox' / 'IMG_4502.jpg').write_bytes(fx['jpeg_le_original.jpg'][0])
    sys.argv = ['sightings.py', '--offline', '--actor', 'anglil', '--credit', 'Angli Liu',
                '--today', '2027-01-06']
    S.main()
    out = json.loads((db / 'sightings.json').read_text())
    d = json.loads((db / 'direct.json').read_text())
    check(len(d) == 1 and d[0]['id'] == 'c-0001' and d[0]['coords_from'] == 'photo GPS'
          and d[0]['captured'] == '2026-07-24' and d[0]['verified_by'] == ['Angli Liu'],
          f'inbox: committee record wrong: {d}')
    check(not (db / 'inbox' / 'IMG_4502.jpg').exists(), 'inbox: original not removed')
    check((db / 'inbox' / 'unplaced.jpg').exists(), 'inbox: a photo with no location was consumed')
    check(out['verified'][0]['id'] == 'c-0001' and out['verified'][0]['via'] == 'committee',
          'inbox record not first in the database')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--photo', help='a real photo that carries GPS metadata')
    args = ap.parse_args()
    fx = fixtures()
    check_reader(fx, args.photo)
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        (tmp / 'fx').mkdir()
        check_page_reader(fx, tmp / 'fx')
        check_pipeline(fx, tmp)
        check_inbox_jpeg(fx, tmp)
        check_uploads(fx, tmp)
        check_committee(fx, tmp)
    if fails:
        print(f'\nFAIL: {len(fails)} problem(s)')
        sys.exit(1)
    print(f'OK: {len(fx)} fixture files read identically by the pipeline'
          f'{" and the page" if shutil.which("node") else ""}; committee review, '
          f're-runs, inbox, upload-form reports and chair-approved committee changes behave.')


if __name__ == '__main__':
    main()
