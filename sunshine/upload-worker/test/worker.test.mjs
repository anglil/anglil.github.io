// Tests for the upload Worker, run with `node --test` (Node 20+): the Worker
// is called directly with real Request/FormData objects and a fake GitHub.
import test from 'node:test';
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import path from 'node:path';
import worker, { stripJpegMetadata, mdEscape, parseCoord, validDate, issueBody, committeeIssue } from '../src/index.js';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const SITE = 'https://anglil.github.io';
const NOW = new Date('2027-01-02T05:00:00Z');
const ENV = { SIGHTINGS_TOKEN: 't0ken' };

function seg(marker, payload) {
  const p = typeof payload === 'string' ? new TextEncoder().encode(payload) : payload;
  return Uint8Array.from([0xff, marker, (p.length + 2) >> 8, (p.length + 2) & 255, ...p]);
}
function jpeg({ exif = true, size = 3000 } = {}) {
  const parts = [Uint8Array.from([0xff, 0xd8]),
    seg(0xe0, 'JFIF\0\x01\x01\0\0\x01\0\x01\0\0'),
    exif ? seg(0xe1, 'Exif\0\0MM\0*GPS 13.1298S 76.3636W serial ABC123') : new Uint8Array(),
    seg(0xe2, 'ICC_PROFILE\0sRGB'),
    exif ? seg(0xfe, 'camera owner: Jane') : new Uint8Array(),
    seg(0xdb, new Uint8Array(65).fill(1)),
    seg(0xda, new Uint8Array(10).fill(2)),
    new Uint8Array(size).fill(0x55),
    Uint8Array.from([0xff, 0xd9])];
  const out = new Uint8Array(parts.reduce((a, b) => a + b.length, 0));
  let w = 0;
  for (const b of parts) { out.set(b, w); w += b.length; }
  return out;
}
const has = (u8, text) => Buffer.from(u8).includes(Buffer.from(text));

function fakeGitHub({ issues = [], put = [201], issue = 201 } = {}) {
  const calls = [];
  globalThis.fetch = async (url, init = {}) => {
    const u = new URL(url), method = init.method || 'GET';
    calls.push({ method, path: u.pathname, search: u.search, body: init.body ? JSON.parse(init.body) : null,
                 auth: init.headers && init.headers.Authorization });
    if (method === 'GET' && u.pathname.endsWith('/issues')) return new Response(JSON.stringify(issues), { status: 200 });
    if (method === 'GET' && u.pathname.startsWith('/users/')) {
      const who = u.pathname.slice(7);
      if (who === 'nobody') return new Response('{"message":"Not Found"}', { status: 404 });
      return new Response(JSON.stringify({ login: who, type: who === 'some-org' ? 'Organization' : 'User' }), { status: 200 });
    }
    if (method === 'PUT') return new Response('{"content":{}}', { status: put.length > 1 ? put.shift() : put[0] });
    if (method === 'POST' && u.pathname.endsWith('/issues'))
      return new Response(JSON.stringify({ number: 42, html_url: 'https://github.com/anglil/anglil.github.io/issues/42' }), { status: issue });
    return new Response('{}', { status: 404 });
  };
  return calls;
}

function form(over = {}) {
  const f = new FormData();
  const fields = { lat: '-13.129858', lon: '-76.363669', captured: '2026-07-25', source: 'photo GPS',
                   credit: 'Angli @liu [x](y)', note: 'Two palms. Fruiting! <b>hi</b>', agree: 'yes', website: '', ...over };
  for (const [k, v] of Object.entries(fields)) if (v !== null) f.append(k, v);
  if (over.photo !== null) f.append('photo', over.photo || new File([jpeg()], 'sighting.jpg', { type: 'image/jpeg' }));
  return f;
}
const post = (body, { origin = SITE, ip = '203.0.113.7' } = {}) =>
  new Request('https://coconut-sightings.example.workers.dev/submit',
    { method: 'POST', headers: { Origin: origin, 'CF-Connecting-IP': ip }, body });
const call = (req, env = ENV) => worker.fetch(req, env, {}, NOW);

test('CORS preflight and health check', async () => {
  const r = await call(new Request('https://w.dev/submit', { method: 'OPTIONS', headers: { Origin: SITE } }));
  assert.equal(r.status, 204);
  assert.equal(r.headers.get('Access-Control-Allow-Origin'), SITE);
  const h = await (await call(new Request('https://w.dev/', { headers: { Origin: SITE } }))).json();
  assert.deepEqual(h, { ok: true, service: 'coconut-sightings-upload', ready: true, committee: false });
  const h2 = await (await call(new Request('https://w.dev/'), {})).json();
  assert.equal(h2.ready, false);
});

test('refuses other sites, an unconfigured service, and bots', async () => {
  let calls = fakeGitHub();
  let r = await call(post(form(), { origin: 'https://evil.example' }));
  assert.equal(r.status, 403);
  assert.equal(r.headers.get('Access-Control-Allow-Origin'), null);
  r = await call(post(form()), {});
  assert.equal(r.status, 503);
  r = await call(post(form({ website: 'http://spam.example' })));
  assert.deepEqual(await r.json(), { ok: true, queued: false });
  assert.equal(calls.length, 0, 'nothing may reach GitHub');
});

test('validates the report', async () => {
  const cases = [
    [{ photo: null }, 400], [{ photo: new File([new Uint8Array(2000).fill(1)], 'x.png') }, 415],
    [{ photo: new File([jpeg({ size: 10 }).slice(0, 500)], 'x.jpg') }, 400],
    [{ lat: '95' }, 400], [{ lon: 'abc' }, 400], [{ lat: '0', lon: '0' }, 400], [{ agree: 'no' }, 400],
  ];
  for (const [over, status] of cases) {
    const calls = fakeGitHub();
    const r = await call(post(form(over)));
    assert.equal(r.status, status, JSON.stringify(Object.keys(over)));
    assert.equal(calls.length, 0);
    assert.equal(r.headers.get('Access-Control-Allow-Origin'), SITE, 'errors must be readable by the map');
  }
});

test('stores a clean photo and files the report', async () => {
  const calls = fakeGitHub();
  const r = await call(post(form()));
  assert.equal(r.status, 201);
  const out = await r.json();
  assert.equal(out.ok, true);
  assert.equal(out.record, 'https://github.com/anglil/anglil.github.io/issues/42');
  assert.match(out.id, /^20270102-[0-9a-f]{8}$/);
  assert.deepEqual(calls.map(c => c.method + ' ' + c.path.replace(/uploads\/.*/, 'uploads/…')),
    ['GET /repos/anglil/anglil.github.io/issues', 'PUT /repos/anglil/anglil.github.io/contents/uploads/…',
     'POST /repos/anglil/anglil.github.io/issues']);
  assert.ok(calls.every(c => c.auth === 'Bearer t0ken'));
  const put = calls[1];
  assert.equal(put.path, `/repos/anglil/anglil.github.io/contents/uploads/2027/${out.id}.jpg`);
  assert.equal(put.body.branch, 'sighting-uploads');
  const stored = new Uint8Array(Buffer.from(put.body.content, 'base64'));
  assert.ok(!has(stored, 'Exif') && !has(stored, 'serial') && !has(stored, 'Jane'), 'metadata left in the stored photo');
  assert.ok(has(stored, 'JFIF') && has(stored, 'ICC_PROFILE'), 'JFIF or colour profile lost');
  assert.equal(stored[stored.length - 2], 0xff); assert.equal(stored[stored.length - 1], 0xd9);
  const iss = calls[2].body;
  assert.equal(iss.title, 'Coconut sighting at -13.12986, -76.36367');
  assert.deepEqual(iss.labels, ['coconut-sighting']);
  assert.ok(iss.body.includes(`![${out.id}](https://raw.githubusercontent.com/anglil/anglil.github.io/sighting-uploads/uploads/2027/${out.id}.jpg)`));
  assert.ok(!iss.body.includes('203.0.113.7'), 'raw IP written to a public issue');
  assert.ok(!/@liu/.test(iss.body), 'an @mention survived');
  assert.ok(!iss.body.includes('<b>'), 'HTML survived');
  assert.match(iss.body, /<!-- coconut-sightings:upload v1 visitor:[0-9a-f]{12} -->/);
  // the pipeline must read exactly what the visitor typed back out of it
  const parsed = JSON.parse(execFileSync('python3', ['-c', `
import json, sys
sys.path.insert(0, ${JSON.stringify(path.join(HERE, '..', '..', 'src'))})
import sightings as S
f = S.parse_form(sys.stdin.read())
print(json.dumps({k: f.get(k) for k in ('latitude', 'longitude', 'captured', 'source')} |
                 {'credit': S.form_text(f.get('credit'), 60), 'notes': S.form_text(f.get('notes'), 280),
                  'photos': S.photo_links(f.get('photo', ''), 'anglil/anglil.github.io'),
                  'ticks': f.get('terms', '').count('[X]')}))
`], { input: iss.body }).toString());
  assert.equal(parsed.latitude, '-13.129858');
  assert.equal(parsed.captured, '2026-07-25');
  assert.equal(parsed.source, 'photo GPS');
  assert.equal(parsed.credit, 'Angli @\u200bliu [x](y)');
  assert.equal(parsed.notes, 'Two palms. Fruiting! <b>hi</b>');
  assert.equal(parsed.photos.length, 1);
  assert.equal(parsed.ticks, 2);
});

test('hourly limits, per visitor and overall', async () => {
  const visitor = (await crypto.subtle.digest('SHA-256', new TextEncoder().encode('t0ken|203.0.113.7')));
  const vhex = [...new Uint8Array(visitor)].map(b => b.toString(16).padStart(2, '0')).join('').slice(0, 12);
  const mk = (n, who, minsAgo = 10) => Array.from({ length: n }, (_, k) => ({
    created_at: new Date(NOW.getTime() - minsAgo * 60e3).toISOString(),
    body: `x <!-- coconut-sightings:upload v1 visitor:${who} -->` }));
  let calls = fakeGitHub({ issues: mk(4, vhex) });
  assert.equal((await call(post(form()))).status, 429);
  assert.equal(calls.length, 1);
  calls = fakeGitHub({ issues: mk(20, 'aaaaaaaaaaaa') });
  assert.equal((await call(post(form()))).status, 429);
  calls = fakeGitHub({ issues: [...mk(4, vhex, 90), ...mk(3, vhex)] });     // older than an hour don't count
  assert.equal((await call(post(form()))).status, 201);
  calls = fakeGitHub({ issues: mk(4, vhex).map(i => ({ ...i, body: 'a report filed through the GitHub form' })) });
  assert.equal((await call(post(form()))).status, 201, 'form reports are not uploads');
});

test('retries a moved branch once and reports a missing one', async () => {
  let calls = fakeGitHub({ put: [409, 201] });
  assert.equal((await call(post(form()))).status, 201);
  assert.equal(calls.filter(c => c.method === 'PUT').length, 2);
  calls = fakeGitHub({ put: [404] });
  assert.equal((await call(post(form()))).status, 503);
  assert.equal(calls.filter(c => c.method === 'POST').length, 0);
  calls = fakeGitHub({ issue: 500 });
  assert.equal((await call(post(form()))).status, 502);
});

test('helpers', () => {
  assert.equal(parseCoord(' -13.5 ', 90), -13.5);
  assert.equal(parseCoord('\u221276.1', 180), -76.1);
  assert.equal(parseCoord('91', 90), null);
  assert.equal(parseCoord('1e3', 180), null);
  assert.equal(validDate('2026-02-30', NOW), null);
  assert.equal(validDate('2026-07-25', NOW), '2026-07-25');
  assert.equal(validDate('2031-01-01', NOW), null);
  assert.equal(mdEscape('a_b [c](d) @e'), 'a\\_b \\[c\\]\\(d\\) @\u200be');
  assert.equal(stripJpegMetadata(new Uint8Array([1, 2, 3])), null);
  assert.ok(issueBody({ id: 'x', photoUrl: 'u', lat: '1', lon: '2', captured: '', source: 'entered',
                        credit: 'A', note: '', visitor: 'v' }).includes('### Notes\n\n_No response_'));
});

// ------------------------------------------------------------ the committee panel

function fakeKV({ fail = false } = {}) {
  const store = new Map();
  return { store, async put(k, v, o) { if (fail) throw new Error('kv down'); store.set(k, { v: JSON.parse(v), o }); } };
}
function cform(over = {}) {
  const f = new FormData();
  const fields = { action: 'join', name: 'Jane @Doe', email: 'jane.doe@example.org', github: 'jane-doe',
                   bio: 'Palm nerd in Florida (Miami); I map palms_near_the_coast.', agree: 'yes', website: '', ...over };
  for (const [k, v] of Object.entries(fields)) if (v !== null) f.append(k, v);
  return f;
}
const cpost = (body, { ip = '203.0.113.7' } = {}) =>
  new Request('https://coconut-sightings.example.workers.dev/committee',
    { method: 'POST', headers: { Origin: SITE, 'CF-Connecting-IP': ip }, body });

test('committee: closed without its private store', async () => {
  const calls = fakeGitHub();
  const r = await call(cpost(cform()));
  assert.equal(r.status, 503);
  assert.equal(calls.length, 0);
});

test('committee: validates the request', async () => {
  const cases = [{ email: 'not-an-email' }, { email: 'a@b' }, { name: '' }, { github: 'bad_login!' },
                 { github: '-dash' }, { bio: 'short' }, { agree: null }, { action: 'promote' },
                 { action: 'remove', member: 'second', reason: 'no' }, { action: 'remove', member: '', reason: 'inactive' }];
  for (const over of cases) {
    const calls = fakeGitHub(), kv = fakeKV();
    const r = await call(cpost(cform(over)), { ...ENV, COMMITTEE: kv });
    assert.equal(r.status, 400, JSON.stringify(over));
    assert.equal(calls.length, 0);
    assert.equal(kv.store.size, 0);
  }
  const calls = fakeGitHub(), kv = fakeKV();
  assert.deepEqual(await (await call(cpost(cform({ website: 'x' })), { ...ENV, COMMITTEE: kv })).json(), { ok: true, queued: false });
  assert.equal(calls.length + kv.store.size, 0, 'the honeypot reached GitHub or the store');
});

test('committee: an application, with the email kept out of the issue', async () => {
  const calls = fakeGitHub(), kv = fakeKV();
  const r = await call(cpost(cform()), { ...ENV, COMMITTEE: kv });
  assert.equal(r.status, 201);
  const out = await r.json();
  assert.match(out.ref, /^2027-01-02-[0-9a-f]{8}$/);
  assert.equal(out.record, 'https://github.com/anglil/anglil.github.io/issues/42');
  assert.deepEqual(calls.map(c => c.method + ' ' + c.path),
    ['GET /repos/anglil/anglil.github.io/issues', 'GET /users/jane-doe', 'POST /repos/anglil/anglil.github.io/issues']);
  const saved = kv.store.get(`committee/${out.ref}`);
  assert.equal(saved.v.email, 'jane.doe@example.org');
  assert.equal(saved.v.login, 'jane-doe');
  assert.equal(saved.v.record, out.record);
  assert.deepEqual(saved.o.metadata, { kind: 'application', name: 'Jane @Doe', issue: 42 });
  const iss = calls[2].body;
  assert.equal(iss.title, 'Committee application: Jane @\u200bDoe');
  assert.deepEqual(iss.labels, ['committee-application']);
  assert.ok(!iss.body.includes('jane.doe@example.org') && !iss.body.includes('example.org'), 'the email reached a public issue');
  assert.ok(iss.body.includes(out.ref));
  assert.match(iss.body, /<!-- coconut-sightings:committee v1 visitor:[0-9a-f]{12} ref:2027-01-02-[0-9a-f]{8} -->/);
  const parsed = JSON.parse(execFileSync('python3', ['-c', `
import json, sys
sys.path.insert(0, ${JSON.stringify(path.join(HERE, '..', '..', 'src'))})
import sightings as S
f = S.parse_form(sys.stdin.read(), S.COMMITTEE_FORM_KEYS)
print(json.dumps({'login': S.MD_ESCAPE.sub(r'\\1', f['login']), 'name': S.form_text(f['name'], 60),
                  'bio': S.form_text(f['bio'], 300), 'valid': bool(S.LOGIN_RE.fullmatch(S.MD_ESCAPE.sub(r'\\1', f['login'])))}))
`], { input: iss.body }).toString());
  assert.deepEqual(parsed, { login: 'jane-doe', name: 'Jane @\u200bDoe', valid: true,
                             bio: 'Palm nerd in Florida (Miami); I map palms_near_the_coast.' });
});

test('committee: unknown or organization accounts, and a failed store, file nothing', async () => {
  for (const [github, status] of [['nobody', 400], ['some-org', 400]]) {
    const calls = fakeGitHub(), kv = fakeKV();
    const r = await call(cpost(cform({ github })), { ...ENV, COMMITTEE: kv });
    assert.equal(r.status, status, github);
    assert.equal(kv.store.size, 0);
    assert.ok(!calls.some(c => c.method === 'POST'));
  }
  const calls = fakeGitHub();
  const r = await call(cpost(cform()), { ...ENV, COMMITTEE: fakeKV({ fail: true }) });
  assert.equal(r.status, 500);
  assert.ok(!calls.some(c => c.method === 'POST'), 'an issue was filed although the email was not stored');
});

test('committee: a removal request, and the hourly limit', async () => {
  let calls = fakeGitHub(), kv = fakeKV();
  const r = await call(cpost(cform({ action: 'remove', member: '@second', reason: 'Inactive for a year' })), { ...ENV, COMMITTEE: kv });
  assert.equal(r.status, 201);
  const iss = calls.find(c => c.method === 'POST').body;
  assert.equal(iss.title, 'Committee removal request: second');
  assert.deepEqual(iss.labels, ['committee-removal']);
  assert.ok(iss.body.includes('### Member\n\nsecond') && iss.body.includes('Inactive for a year'));
  assert.ok(!iss.body.includes('example.org'));
  assert.equal([...kv.store.values()][0].v.kind, 'removal');
  assert.ok(!calls.some(c => c.path.startsWith('/users/')), 'a removal does not need an account check');
  const visitor = [...new Uint8Array(await crypto.subtle.digest('SHA-256', new TextEncoder().encode('t0ken|203.0.113.7')))]
    .map(b => b.toString(16).padStart(2, '0')).join('').slice(0, 12);
  calls = fakeGitHub({ issues: Array.from({ length: 3 }, () => ({ created_at: new Date(NOW.getTime() - 60e3).toISOString(),
    body: `<!-- coconut-sightings:committee v1 visitor:${visitor} ref:x -->` })) });
  assert.equal((await call(cpost(cform()), { ...ENV, COMMITTEE: fakeKV() })).status, 429);
  // sighting uploads do not count against committee requests, nor the reverse
  calls = fakeGitHub({ issues: Array.from({ length: 3 }, () => ({ created_at: new Date(NOW.getTime() - 60e3).toISOString(),
    body: `<!-- coconut-sightings:upload v1 visitor:${visitor} -->` })) });
  assert.equal((await call(cpost(cform()), { ...ENV, COMMITTEE: fakeKV() })).status, 201);
});

test('committee: issue text', () => {
  const a = committeeIssue({ kind: 'application', name: 'A', login: 'a-b', bio: 'x'.repeat(12), ref: 'r', visitor: 'v' });
  assert.ok(a.body.includes('### GitHub username\n\na\\-b'));
  const b = committeeIssue({ kind: 'removal', name: 'N', member: 'm', reason: 'because', ref: 'r', visitor: 'v' });
  assert.ok(b.body.includes('### Requested by\n\nN (email kept privately'));
});
