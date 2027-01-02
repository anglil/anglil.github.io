// Coconut palm sightings: the upload service behind "+ Submit a sighting" on
// https://anglil.github.io/sunshine/ (the "Coconut: palm sightings" layer).
//
// The map re-saves the visitor's photo as a plain JPEG, without its metadata,
// and POSTs it here with the coordinates it read from the photo. This Worker
// checks the report, commits the photo to the repository's sighting-uploads
// branch and opens a coconut-sighting issue in the same format as the GitHub
// issue form. From there nothing changes: the Coconut sightings workflow puts
// the report in the verification queue, committee members reply /verify or
// /reject, and a verified palm goes on the map.
//
// Configuration (wrangler.toml [vars]): REPO, UPLOAD_BRANCH, ALLOWED_ORIGINS,
// MAX_BYTES, MAX_PER_HOUR, MAX_PER_IP_PER_HOUR. Secret: SIGHTINGS_TOKEN, a
// fine-grained GitHub token for REPO with Contents and Issues read/write,
// set by .github/workflows/deploy_upload_worker.yml.
//
// Abuse limits without any storage of its own: uploads are accepted only from
// the map's origin, a hidden honeypot field drops naive bots, and the issues
// this Worker opened in the last hour are counted, overall and per visitor.
// A visitor is a salted hash of their IP address (salted with the token, so
// it cannot be reversed), written into a hidden comment in the issue.
//
// POST /committee takes the map's Committee panel: an application to join
// (name, email, GitHub username, a short description) or a request to remove
// a member. It opens a committee-application or committee-removal issue that
// only the chair's /approve or /decline decides (sightings.py applies it). The
// email never goes into the public repository: it is stored in the COMMITTEE
// KV namespace under a reference printed in the issue, where only the account
// owner can read it (Cloudflare dashboard > Storage & databases > KV).

const DEFAULTS = {
  REPO: 'anglil/anglil.github.io',
  UPLOAD_BRANCH: 'sighting-uploads',
  ALLOWED_ORIGINS: 'https://anglil.github.io',
  MAX_BYTES: '8000000',
  MAX_PER_HOUR: '20',
  MAX_PER_IP_PER_HOUR: '4',
  MAX_COMMITTEE_PER_HOUR: '12',
  MAX_COMMITTEE_PER_IP_PER_HOUR: '3',
};
const SOURCES = ['photo GPS', 'file name', 'map click', 'entered'];
const MARK = '<!-- coconut-sightings:upload';
const CMARK = '<!-- coconut-sightings:committee';
const LABEL = 'coconut-sighting';
const LOGIN_RE = /^[A-Za-z0-9](?:[A-Za-z0-9]|-(?=[A-Za-z0-9])){0,38}$/;
const EMAIL_RE = /^[^\s@<>()[\]\\,;:"']{1,64}@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,24}$/;

const cfg = (env, k) => (env && env[k] !== undefined && env[k] !== '' ? String(env[k]) : DEFAULTS[k]);

function json(obj, status, cors) {
  return new Response(JSON.stringify(obj), {
    status,
    headers: { 'Content-Type': 'application/json; charset=utf-8', 'Cache-Control': 'no-store', ...cors },
  });
}

export function cleanText(s, limit) {
  return String(s || '')
    .replace(/[\u0000-\u0008\u000b-\u001f\u007f-\u009f\u200b-\u200f\u202a-\u202e\u2060-\u2064\ufeff]/g, '')
    .replace(/<!--[\s\S]*?-->/g, '')
    .replace(/\s+/g, ' ')
    .trim()
    .slice(0, limit);
}

// Text a visitor typed goes into a public issue: escape Markdown so it stays
// text, and break @mentions so nobody can make the issue ping a stranger.
// sightings.py undoes the backslash escapes when it reads the issue.
export function mdEscape(s) {
  return s.replace(/[\\`*_{}\[\]()#+\-.!|<>~]/g, c => '\\' + c).replace(/@/g, '@\u200b');
}

export function parseCoord(s, lim) {
  const t = String(s || '').trim().replace(/\u2212/g, '-');
  if (!/^[+-]?\d{1,3}(\.\d{1,8})?$/.test(t)) return null;
  const x = Number(t);
  return Math.abs(x) <= lim ? x : null;
}

export function validDate(s, now = new Date()) {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(s || ''));
  if (!m) return null;
  const y = +m[1], mo = +m[2], d = +m[3];
  const t = new Date(Date.UTC(y, mo - 1, d));
  if (t.getUTCFullYear() !== y || t.getUTCMonth() !== mo - 1 || t.getUTCDate() !== d) return null;
  if (y < 1990 || t.getTime() > now.getTime() + 2 * 86400e3) return null;
  return m[0];
}

// Drop everything in a JPEG's header that can describe the camera, the person
// or the place (Exif, XMP, IPTC, comments, maker segments); keep what the
// decoder needs, plus JFIF, the ICC colour profile and Adobe's colour marker.
export function stripJpegMetadata(u8) {
  if (u8[0] !== 0xff || u8[1] !== 0xd8) return null;
  const keep = [u8.subarray(0, 2)];
  let p = 2;
  while (p + 4 <= u8.length) {
    if (u8[p] !== 0xff) return null;
    const m = u8[p + 1];
    if (m === 0xff) { p++; continue; }
    if (m === 0xda) { keep.push(u8.subarray(p)); break; }        // start of scan: image data follows
    if (m === 0xd9) { keep.push(u8.subarray(p, p + 2)); break; }
    if ((m >= 0xd0 && m <= 0xd7) || m === 0x01) { keep.push(u8.subarray(p, p + 2)); p += 2; continue; }
    const len = (u8[p + 2] << 8) | u8[p + 3];
    if (len < 2 || p + 2 + len > u8.length) return null;
    const drop = m === 0xe1 || m === 0xed || m === 0xfe ||        // Exif/XMP, IPTC, comment
      (m >= 0xe3 && m <= 0xec) || m === 0xef;                      // APP3-APP12, APP15
    if (!drop) keep.push(u8.subarray(p, p + 2 + len));
    p += 2 + len;
  }
  const out = new Uint8Array(keep.reduce((a, b) => a + b.length, 0));
  let w = 0;
  for (const b of keep) { out.set(b, w); w += b.length; }
  return out;
}

function base64(u8) {
  let s = '';
  for (let i = 0; i < u8.length; i += 0x8000) s += String.fromCharCode.apply(null, u8.subarray(i, i + 0x8000));
  return btoa(s);
}

async function sha256hex(s) {
  const d = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(s));
  return [...new Uint8Array(d)].map(b => b.toString(16).padStart(2, '0')).join('');
}

async function gh(env, method, path, body) {
  return ghApi(env, method, `/repos/${cfg(env, 'REPO')}${path}`, body);
}

async function ghApi(env, method, path, body) {
  const r = await fetch(`https://api.github.com${path}`, {
    method,
    headers: {
      Authorization: `Bearer ${env.SIGHTINGS_TOKEN}`,
      Accept: 'application/vnd.github+json',
      'X-GitHub-Api-Version': '2022-11-28',
      'User-Agent': 'coconut-sightings-upload',
      ...(body ? { 'Content-Type': 'application/json' } : {}),
    },
    body: body ? JSON.stringify(body) : undefined,
  });
  const text = await r.text();
  let data = null;
  try { data = text ? JSON.parse(text) : null; } catch (e) { data = null; }
  return { status: r.status, data };
}

async function recentUploads(env, visitor, now, mark = MARK, label = LABEL) {
  const hourAgo = new Date(now.getTime() - 3600e3);
  const q = `?${label ? `labels=${label}&` : ''}state=all&sort=created&direction=desc&per_page=100&since=${hourAgo.toISOString()}`;
  const r = await gh(env, 'GET', `/issues${q}`);
  if (r.status !== 200 || !Array.isArray(r.data)) throw new Error(`listing issues: HTTP ${r.status}`);
  let total = 0, fromVisitor = 0;
  for (const i of r.data) {
    if (new Date(i.created_at) < hourAgo || !(i.body || '').includes(mark)) continue;
    total++;
    if ((i.body || '').includes(`visitor:${visitor}`)) fromVisitor++;
  }
  return { total, fromVisitor };
}

export function issueBody(f) {
  const sec = (label, v) => `### ${label}\n\n${v || '_No response_'}\n\n`;
  return '_Sent from the upload form on the map._\n\n' +
    sec('Photo', `![${f.id}](${f.photoUrl})`) +
    sec('Latitude', f.lat) + sec('Longitude', f.lon) + sec('Date taken', f.captured) +
    sec('Where the coordinates came from', f.source) + sec('Credit', mdEscape(f.credit)) +
    sec('Notes', f.note ? mdEscape(f.note) : '') +
    sec('Confirmations',
      '- [X] The palm is planted in the ground outdoors, not potted, under glass or wrapped for winter.\n' +
      '- [X] I took this photo and agree to it being published on the map under CC BY 4.0, credited as above.') +
    `${MARK} v1 visitor:${f.visitor} -->\n`;
}

async function submit(request, env, cors, now) {
  const maxBytes = Number(cfg(env, 'MAX_BYTES'));
  const len = Number(request.headers.get('Content-Length') || 0);
  if (len > maxBytes + 65536) return json({ ok: false, error: 'the photo is too large' }, 413, cors);
  let form;
  try { form = await request.formData(); } catch (e) { return json({ ok: false, error: 'the upload was not a form' }, 400, cors); }
  // the honeypot is invisible on the map; anything typed there is a bot
  if (cleanText(form.get('website'), 100)) return json({ ok: true, queued: false }, 200, cors);
  const photo = form.get('photo');
  if (!photo || typeof photo === 'string' || typeof photo.arrayBuffer !== 'function')
    return json({ ok: false, error: 'no photo was attached' }, 400, cors);
  if (photo.size > maxBytes) return json({ ok: false, error: 'the photo is too large' }, 413, cors);
  if (photo.size < 1024) return json({ ok: false, error: 'the photo is empty or damaged' }, 400, cors);
  const raw = new Uint8Array(await photo.arrayBuffer());
  if (raw[0] !== 0xff || raw[1] !== 0xd8 || raw[2] !== 0xff)
    return json({ ok: false, error: 'the photo must be a JPEG (the map converts it for you)' }, 415, cors);
  const bytes = stripJpegMetadata(raw);
  if (!bytes) return json({ ok: false, error: 'the photo is damaged' }, 400, cors);
  const lat = parseCoord(form.get('lat'), 90), lon = parseCoord(form.get('lon'), 180);
  if (lat === null || lon === null || (lat === 0 && lon === 0))
    return json({ ok: false, error: 'the coordinates are missing or out of range' }, 400, cors);
  if (form.get('agree') !== 'yes') return json({ ok: false, error: 'the confirmation was not ticked' }, 400, cors);
  const captured = validDate(form.get('captured'), now) || '';
  const src = String(form.get('source') || '');
  const source = SOURCES.includes(src) ? src : 'entered';
  const credit = cleanText(form.get('credit'), 60) || 'Anonymous';
  const note = cleanText(form.get('note'), 280);

  const ip = request.headers.get('CF-Connecting-IP') || 'unknown';
  const visitor = (await sha256hex(`${env.SIGHTINGS_TOKEN}|${ip}`)).slice(0, 12);
  const seen = await recentUploads(env, visitor, now);
  if (seen.fromVisitor >= Number(cfg(env, 'MAX_PER_IP_PER_HOUR')) || seen.total >= Number(cfg(env, 'MAX_PER_HOUR')))
    return json({ ok: false, error: 'too many uploads in the last hour; please try again later' }, 429, cors);

  const day = now.toISOString().slice(0, 10);
  const id = `${day.replace(/-/g, '')}-${crypto.randomUUID().slice(0, 8)}`;
  const path = `uploads/${day.slice(0, 4)}/${id}.jpg`;
  const branch = cfg(env, 'UPLOAD_BRANCH');
  const put = { message: `Sighting upload ${id}`, content: base64(bytes), branch };
  let r = await gh(env, 'PUT', `/contents/${path}`, put);
  if (r.status === 409) {                       // another upload moved the branch: once more
    await new Promise(res => setTimeout(res, 400));
    r = await gh(env, 'PUT', `/contents/${path}`, put);
  }
  if (r.status === 404 || r.status === 422)
    return json({ ok: false, error: 'the upload store is not ready yet; please try again later' }, 503, cors);
  if (r.status !== 201 && r.status !== 200)
    return json({ ok: false, error: 'the photo could not be stored; please try again' }, 502, cors);

  const photoUrl = `https://raw.githubusercontent.com/${cfg(env, 'REPO')}/${branch}/${path}`;
  const f = { id, photoUrl, lat: lat.toFixed(6), lon: lon.toFixed(6), captured, source, credit, note, visitor };
  const title = `Coconut sighting at ${lat.toFixed(5)}, ${lon.toFixed(5)}`;
  const iss = await gh(env, 'POST', '/issues', { title, body: issueBody(f), labels: [LABEL] });
  if (iss.status !== 201 || !iss.data)
    return json({ ok: false, error: 'the report could not be filed; please try again' }, 502, cors);
  return json({ ok: true, queued: true, id, number: iss.data.number, record: iss.data.html_url, photo: photoUrl }, 201, cors);
}

export function committeeIssue(f) {
  const sec = (label, v) => `### ${label}\n\n${v || '_No response_'}\n\n`;
  const kept = `kept privately by the upload service under reference \`${f.ref}\`; only the chair can see it.`;
  const head = '_Sent from the Committee panel on the map._\n\n';
  const tail = `${CMARK} v1 visitor:${f.visitor} ref:${f.ref} -->\n`;
  const safeTitle = t => t.replace(/@/g, '@\u200b');
  if (f.kind === 'application')
    return { title: safeTitle(`Committee application: ${f.name}`), labels: ['committee-application'],
      body: head + sec('Name', mdEscape(f.name)) + sec('GitHub username', mdEscape(f.login)) +
        sec('About', mdEscape(f.bio)) + sec('Email', kept[0].toUpperCase() + kept.slice(1)) + tail };
  return { title: safeTitle(`Committee removal request: ${f.member}`), labels: ['committee-removal'],
    body: head + sec('Member', mdEscape(f.member)) + sec('Reason', mdEscape(f.reason)) +
      sec('Requested by', `${mdEscape(f.name)} (email ${kept})`) + tail };
}

async function committee(request, env, cors, now) {
  if (!env.COMMITTEE || typeof env.COMMITTEE.put !== 'function')
    return json({ ok: false, error: 'committee requests are not open yet' }, 503, cors);
  let form;
  try { form = await request.formData(); } catch (e) { return json({ ok: false, error: 'the request was not a form' }, 400, cors); }
  if (cleanText(form.get('website'), 100)) return json({ ok: true, queued: false }, 200, cors);
  const bad = msg => json({ ok: false, error: msg }, 400, cors);
  const name = cleanText(form.get('name'), 60);
  const email = String(form.get('email') || '').trim();
  if (!name) return bad('enter your name');
  if (email.length > 254 || !EMAIL_RE.test(email)) return bad('enter a valid email address');
  let rec;
  const action = String(form.get('action') || '');
  if (action === 'join') {
    const login = String(form.get('github') || '').trim().replace(/^@/, '');
    const bio = cleanText(form.get('bio'), 300);
    if (!LOGIN_RE.test(login)) return bad('enter a valid GitHub username');
    if (bio.length < 10) return bad('add a line or two about yourself');
    if (form.get('agree') !== 'yes') return bad('the confirmation was not ticked');
    rec = { kind: 'application', login, bio };
  } else if (action === 'remove') {
    const member = String(form.get('member') || '').trim().replace(/^@/, '');
    const reason = cleanText(form.get('reason'), 300);
    if (!LOGIN_RE.test(member)) return bad('choose the member to remove');
    if (reason.length < 5) return bad('give a reason');
    rec = { kind: 'removal', member, reason };
  } else return bad('unknown request');

  const ip = request.headers.get('CF-Connecting-IP') || 'unknown';
  const visitor = (await sha256hex(`${env.SIGHTINGS_TOKEN}|${ip}`)).slice(0, 12);
  const seen = await recentUploads(env, visitor, now, CMARK, null);
  if (seen.fromVisitor >= Number(cfg(env, 'MAX_COMMITTEE_PER_IP_PER_HOUR')) ||
      seen.total >= Number(cfg(env, 'MAX_COMMITTEE_PER_HOUR')))
    return json({ ok: false, error: 'too many requests in the last hour; please try again later' }, 429, cors);
  if (rec.kind === 'application') {
    const u = await ghApi(env, 'GET', `/users/${rec.login}`);
    if (u.status === 404) return bad(`there is no GitHub account called ${rec.login}`);
    if (u.status !== 200 || !u.data) return json({ ok: false, error: 'GitHub could not be reached; please try again' }, 502, cors);
    if (u.data.type && u.data.type !== 'User') return bad(`${rec.login} is an organization, not a personal GitHub account`);
  }
  // the email is stored first: if that fails, nothing public is filed
  const ref = `${now.toISOString().slice(0, 10)}-${crypto.randomUUID().slice(0, 8)}`;
  try {
    await env.COMMITTEE.put(`committee/${ref}`, JSON.stringify({ ...rec, name, email, created: now.toISOString() }),
      { metadata: { kind: rec.kind, name } });
  } catch (e) {
    return json({ ok: false, error: 'the request could not be stored; please try again' }, 500, cors);
  }
  const iss = committeeIssue({ ...rec, name, ref, visitor });
  const r = await gh(env, 'POST', '/issues', iss);
  if (r.status !== 201 || !r.data) return json({ ok: false, error: 'the request could not be filed; please try again' }, 502, cors);
  try {
    await env.COMMITTEE.put(`committee/${ref}`, JSON.stringify({ ...rec, name, email, created: now.toISOString(),
      record: r.data.html_url }), { metadata: { kind: rec.kind, name, issue: r.data.number } });
  } catch (e) { /* the record link is a convenience; the reference is already in the issue */ }
  return json({ ok: true, queued: true, ref, number: r.data.number, record: r.data.html_url }, 201, cors);
}

export default {
  async fetch(request, env, ctx, now = new Date()) {
    const url = new URL(request.url);
    const origin = request.headers.get('Origin') || '';
    const allowed = cfg(env, 'ALLOWED_ORIGINS').split(',').map(s => s.trim()).filter(Boolean);
    const cors = allowed.includes(origin) ? { 'Access-Control-Allow-Origin': origin, Vary: 'Origin' } : { Vary: 'Origin' };
    if (request.method === 'OPTIONS')
      return new Response(null, { status: 204, headers: { ...cors, 'Access-Control-Allow-Methods': 'POST, GET, OPTIONS',
        'Access-Control-Allow-Headers': 'Content-Type', 'Access-Control-Max-Age': '86400' } });
    if (url.pathname === '/' && request.method === 'GET')
      return json({ ok: true, service: 'coconut-sightings-upload', ready: !!env.SIGHTINGS_TOKEN,
                    committee: !!env.COMMITTEE }, 200, cors);
    const route = request.method === 'POST' && { '/submit': submit, '/committee': committee }[url.pathname];
    if (!route) return json({ ok: false, error: 'not found' }, 404, cors);
    if (!cors['Access-Control-Allow-Origin']) return json({ ok: false, error: 'uploads are accepted from the map only' }, 403, cors);
    if (!env.SIGHTINGS_TOKEN) return json({ ok: false, error: 'the upload service is not set up yet' }, 503, cors);
    try {
      return await route(request, env, cors, now);
    } catch (e) {
      console.log('upload failed:', e && e.message);
      return json({ ok: false, error: 'the upload failed on the server; please try again' }, 500, cors);
    }
  },
};
