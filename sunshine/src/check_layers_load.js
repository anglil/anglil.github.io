// Exercise the coconut layer data path against the real files on disk.
//
// check_page_loads.js runs the script's top level, which catches a binding
// read before its declaration. It cannot catch a name that is never declared
// at all when every use sits inside a function that only runs on a click:
// TEMP_ROWS, TEMP_COLS and DEEP were deleted by a bad edit, the top level
// still ran clean, and every coconut layer was dead because ensureTempLoaded
// threw ReferenceError into a catch that replaced it with a readout string.
//
// So this clicks each layer button, waits for the loader, and asserts the
// decoded arrays are the right size and the values are sane. Leaflet is
// stubbed, so drawing cannot be checked here -- scheduleTemp will throw on
// the stub, which is expected and happens after TEMP_DATA is assigned. The
// assertion is on the data, not on the absence of a throw.
//
//   node src/check_layers_load.js

const fs = require('fs');
const path = require('path');
const vm = require('vm');

const ROOT = path.join(__dirname, '..');
const HTML = fs.readFileSync(path.join(ROOT, 'index.html'), 'utf8');
const src = [...HTML.matchAll(/<script>([\s\S]*?)<\/script>/g)].map(m => m[1])[0];

const NUMISH = new Set(['x','y','lat','lng','width','height','top','left','right','bottom',
                        'zoom','length','size','offsetWidth','offsetHeight','clientWidth',
                        'clientHeight','devicePixelRatio']);
const STRISH = new Set(['textContent','innerHTML','value','id','className','href','src','type']);
function any(name = 'stub') {
  // style and dataset must persist per element: code that writes
  // el.style.display and reads it back was otherwise hitting a fresh
  // object each access and always seeing undefined.
  const own = {};
  const f = function () { return any(name); };
  return new Proxy(f, {
    get(t, k) {
      if (k === Symbol.toPrimitive) return () => 0;
      if (k === Symbol.iterator) return function* () {};
      if (typeof k === 'symbol' || k === 'then') return undefined;
      if (k === 'constructor') return Object;
      if (NUMISH.has(k)) return 0;
      if (STRISH.has(k)) return '';
      if (k === 'dataset' || k === 'style') return (own[k] || (own[k] = {}));
      if (k === 'classList') return { add() {}, remove() {}, toggle() {}, contains: () => false };
      if (k === 'children' || k === 'childNodes') return [];
      if (k === 'parentNode' || k === 'parentElement') return null;
      if (k === 'extend') return (o) => { const C = function () {}; C.prototype = o || {}; C.extend = () => C; return C; };
      if (k === 'getBounds') return () => ({ getWest: () => -123.5, getEast: () => -121.5,
                                             getSouth: () => 37, getNorth: () => 38.5, pad: () => any('b') });
      if (k === 'getZoom') return () => 7;
      if (k === 'getSize') return () => ({ x: 900, y: 600 });
      if (k === 'getPixelOrigin') return () => ({ x: 0, y: 0 });
      return any(k);
    },
    set() { return true; }, has() { return true; },
    apply() { return any(name); }, construct() { return any(name); },
  });
}

const buttons = {};
function elementsFor(sel) {
  const attr = /\[data-([a-z]+)/.exec(sel || '');
  const key = attr ? attr[1] : (/#tempMetric/.test(sel || '') ? 't' : /#metric/.test(sel || '') ? 'm' : null);
  let vals = key ? [...new Set([...HTML.matchAll(new RegExp('data-' + key + '="([^"]+)"', 'g'))].map(m => m[1]))] : [];
  if (!vals.length) vals = ['', '', ''];
  return vals.map(v => {
    const store = { dataset: key ? { [key]: v } : {} };
    return new Proxy(any('el'), {
      get(t, k) { return k === 'dataset' ? store.dataset : k === 'onclick' ? store.onclick : t[k]; },
      set(t, k, val) { if (k === 'onclick') { store.onclick = val; if (key === 't') buttons[v] = store; } return true; },
    });
  });
}

const missing = [];
const TEMP_ROWS_EXPECTED = 720 * 1440;
const byId = {};
const sandbox = {
  console: { log() {}, warn() {}, error() {} },
  L: any('L'),
  document: new Proxy({}, {
    get(t, k) {
      if (k === 'querySelectorAll') return elementsFor;
      // getElementById must return the SAME object for an id across calls:
      // code that writes el.style.display and reads it back later is
      // otherwise testing two unrelated stubs and always sees undefined.
      if (k === 'getElementById') return (id) => (byId[id] || (byId[id] = any('el')));
      if (k === 'querySelector' || k === 'createElement') return () => any('el');
      if (k === 'body' || k === 'documentElement' || k === 'head') return any('el');
      if (k === 'addEventListener' || k === 'removeEventListener') return () => {};
      if (k === 'readyState') return 'complete';
      if (typeof k === 'symbol') return undefined;
      return () => any('el');
    }, set() { return true; },
  }),
  navigator: { userAgent: 'node', language: 'en' },
  location: { href: 'https://x.invalid/sunshine/', search: '', hash: '' },
  devicePixelRatio: 1,
  requestAnimationFrame: (f) => { try { f(); } catch (e) {} return 0; },
  cancelAnimationFrame: () => {}, setTimeout: () => 0, clearTimeout: () => {},
  setInterval: () => 0, clearInterval: () => {},
  matchMedia: () => ({ matches: false, addEventListener() {}, addListener() {} }),
  fetch: async (u) => {
    const p = path.join(ROOT, u);
    if (!fs.existsSync(p)) { missing.push(u); throw new Error('404 ' + u); }
    const buf = fs.readFileSync(p);
    return { ok: true, text: async () => buf.toString('utf8'), json: async () => JSON.parse(buf.toString('utf8')) };
  },
  atob: (s) => Buffer.from(s, 'base64').toString('binary'),
  btoa: (s) => Buffer.from(s, 'binary').toString('base64'),
  Blob, Response, DecompressionStream, TextDecoder, URL, URLSearchParams,
  localStorage: { getItem: () => null, setItem() {}, removeItem() {} },
  Image: function () { return any('el'); },
};
sandbox.window = sandbox; sandbox.globalThis = sandbox;
vm.createContext(sandbox);
process.on('unhandledRejection', () => {});

// surface whatever ensureTempLoaded swallows, which is otherwise only ever
// shown to the user as a readout string
let loaderError = null;
sandbox.__loaderError = (e) => { loaderError = (e && e.stack ? e.stack.split('\n')[0] : String(e)); };
const patched = src.replace('tempLoading=null; // retry on next temperature click',
                            '__loaderError(e); tempLoading=null;');
if (patched === src) { console.error('could not hook the loader catch; the source moved'); process.exit(1); }

try { vm.runInContext(patched, sandbox, { filename: 'index.html', timeout: 30000 }); }
catch (e) { console.error('top level threw:', e.constructor.name + ':', e.message); process.exit(1); }

(async () => {
  let bad = 0;
  const keys = Object.keys(buttons);
  const want = [...new Set([...HTML.matchAll(/data-t="([^"]+)"/g)].map(m => m[1]))];
  for (const k of want) {
    if (!buttons[k] || !buttons[k].onclick) { console.error(`${k}: button has no handler`); bad++; }
  }
  if (keys.length) { try { buttons[keys[0]].onclick(); } catch (e) {} }
  await new Promise(r => setTimeout(r, 6000));

  if (missing.length) { console.error('missing data files:', [...new Set(missing)].join(', ')); bad++; }

  const st = vm.runInContext(`(() => {
    if (!TEMP_DATA) return null;
    const plane = TEMP_ROWS * TEMP_COLS;
    const raw = (la, lo, p) => TEMP_DATA.bio[p*plane + Math.floor((90-la)/0.25)*TEMP_COLS + Math.floor((lo+180)/0.25)];
    return { planes: TEMP_DATA.planes.length, bio: TEMP_DATA.bio.length,
             s0: TEMP_DATA.boundary.s0.length,
             funchalWQ: raw(32.65,-16.91,0) / 10, funchalLand: raw(32.65,-16.91,1),
             funchalNight: raw(32.65,-16.91,2) / 10,
             pockets: TEMP_DATA.boundary.pockets.length,
             criteria: TEMP_DATA.boundary.criteria || null,
             // open Atlantic: WorldClim has no data here, and the criterion
             // must stay inert or the false southward indent comes back
             oceanLand: raw(33.0,-20.0,1),
             // the viability tint now reads the shipped pass-fraction plane
             // instead of recomputing S at 0.25 deg; a bad decode would tint
             // the whole map rather than fail, so check its range and that
             // partial cells actually exist
             frac: (() => {
               const F = TEMP_DATA.frac; let lo = 1e9, hi = -1e9, partial = 0;
               for (let i = 0; i < F.length; i++) {
                 if (F[i] < lo) lo = F[i];
                 if (F[i] > hi) hi = F[i];
                 if (F[i] > 0 && F[i] < 100) partial++;
               }
               return { lo, hi, partial, n: F.length };
             })(),
             // The page recomputes S itself for the tint and the hover
             // verdict, so it can drift from the line the builder drew.
             // Score the page's own rule at four sites that pin the sliding
             // coldest-month floor from both sides.
             verdicts: [[23.35,116.68,'Shantou',1],[23.98,121.60,'Hualien',1],
                        [25.03,121.57,'Taipei',0],[25.13,121.74,'Keelung',0],
                        [36.94,-25.14,'Vila do Porto',0],[30.43,-9.60,'Agadir',0],
                        [-15.955,-5.718,'Saint Helena',1]]
               .map(([la,lo,nm,want]) => {
                 const k = Math.floor((90-la)/0.25)*TEMP_COLS + Math.floor((lo+180)/0.25);
                 const P = TEMP_DATA.planes, B = TEMP_DATA.bio;
                 const l1=P[k]/10, l2=P[plane+k]/10, l3=P[2*plane+k]/10;
                 const land=B[plane+k]>0, wqn=B[2*plane+k]/10;
                 let S=Math.min(l1-CRIT.l1, l2-l2floor(wqn,land), l3-CRIT.l3);
                 if(land) S=Math.min(S, wqn-CRIT.wqn);
                 const wp=TEMP_ROWS*TEMP_COLS;
                 const cqt=TEMP_DATA.wet[k]/10, cqp=TEMP_DATA.wet[wp+k];
                 if(land && cqt<CRIT.cqt && cqp>CRIT.cqp) S=Math.min(S,-0.5);
                 const hasLand = land || TEMP_DATA.frac[k] > 0;
                 return { nm, want, got: (S>=0 && hasLand) ? 1 : 0, S: Math.round(S*100)/100 };
               }),
             layers: Object.keys(TEMP) };
  })()`, sandbox);

  if (!st) {
    // the loader assigns TEMP_DATA before it touches Leaflet, so if the data
    // is absent the throw happened during fetch or decode and is real
    console.error('TEMP_DATA never populated' + (loaderError ? '; ensureTempLoaded threw: ' + loaderError : ''));
    process.exit(1);
  }
  // A throw after the data landed is scheduleTemp hitting the Leaflet stub,
  // which this harness cannot provide. Reported, not failed.
  if (loaderError) console.log('note: after the data loaded, drawing threw on the Leaflet stub —', loaderError);
  const expectPlanes = 4 * 720 * 1440, expectBio = 3 * 720 * 1440;
  if (st.planes !== expectPlanes) { console.error(`planes ${st.planes}, expected ${expectPlanes}`); bad++; }
  if (st.bio !== expectBio) { console.error(`bio ${st.bio}, expected ${expectBio}`); bad++; }
  if (!st.s0) { console.error('boundary_S0 empty'); bad++; }
  // Funchal is where the warmest-quarter floor binds, so a wrong plane order
  // or scale shows up here immediately
  if (st.funchalLand !== 1) { console.error(`Funchal land mask ${st.funchalLand}, expected 1`); bad++; }
  // Funchal is also where the night-minimum floor binds
  if (!(st.funchalNight > 16.5 && st.funchalNight < 19)) {
    console.error(`Funchal night minimum ${st.funchalNight}; expected ~17.7`); bad++;
  }
  if (!st.pockets) { console.error('no excluded-pocket rings parsed from the boundary'); bad++; }
  // The coconut section is World-view only. Switching to Bay view must
  // hide it AND drop any coconut layer still selected, or its tint
  // survives into a view whose controls cannot switch it off.
  const scope = vm.runInContext(`(() => {
    const box = document.getElementById('coconutBox');
    if (!box) return { err: 'no #coconutBox element' };
    const before = tempLayer;
    viewMode = 'bayarea'; applyCoconutScope();
    const bay = { display: box.style.display, temp: tempLayer,
                  period: document.getElementById('periodWrap').style.display };
    viewMode = 'world'; applyCoconutScope();
    const world = { display: box.style.display };
    return { before, bay, world };
  })()`, sandbox);
  if (scope.err) { console.error('coconut scope:', scope.err); bad++; }
  else {
    if (!scope.before) { console.error('coconut scope: no layer was active to test with'); bad++; }
    if (scope.bay.display !== 'none') {
      console.error(`coconut box still shown in Bay view (display=${scope.bay.display})`); bad++; }
    if (scope.bay.temp !== null) {
      console.error(`coconut layer ${scope.bay.temp} survived the switch to Bay view`); bad++; }
    if (scope.bay.period !== 'block') {
      console.error(`period controls still hidden in Bay view (display=${scope.bay.period})`); bad++; }
    if (scope.world.display === 'none') {
      console.error('coconut box did not come back in World view'); bad++; }
  }
  if (!st.frac || st.frac.n !== TEMP_ROWS_EXPECTED) {
    console.error('pass-fraction plane missing or wrong size'); bad++;
  } else {
    if (st.frac.lo < 0 || st.frac.hi > 100) {
      console.error(`pass fraction out of range: ${st.frac.lo}..${st.frac.hi}, expected 0..100`); bad++;
    }
    if (st.frac.partial < 100) {
      console.error(`only ${st.frac.partial} partially-passing cells; the fine grid should leave thousands`); bad++;
    }
  }
  for (const v of st.verdicts || []) {
    if (v.got !== v.want) {
      console.error(`page rule puts ${v.nm} ${v.got ? 'in' : 'out'} (S=${v.S}); ` +
                    `expected ${v.want ? 'in' : 'out'}`); bad++;
    }
  }
  // The page hard-codes the thresholds in three places (the viability tint,
  // the hover verdict and the layer legend) while the boundary file carries
  // the ones it was built with. A patch that updates one and not the others
  // ships a line that disagrees with the readout, so compare them.
  const builtWith = st.criteria || {};
  // The page keeps the rule in one CRIT literal that the tint, the hover
  // verdict and the legends all read; parse it and compare against the
  // criteria the boundary file was built with.
  const critSrc = /const CRIT=\{([^}]*)\}/.exec(HTML);
  const pageThr = {};
  if (!critSrc) {
    console.error('page has no CRIT literal to check thresholds against'); bad++;
  } else {
    for (const pair of critSrc[1].split(',')) {
      const m = /^\s*(\w+)\s*:\s*(-?\d+(?:\.\d+)?)\s*$/.exec(pair);
      if (m) pageThr[m[1].toUpperCase()] = parseFloat(m[2]);
    }
  }
  for (const k of Object.keys(builtWith)) {
    if (!(k in pageThr)) { console.error(`page CRIT has no entry for ${k}`); bad++; continue; }
    if (Math.abs(pageThr[k] - builtWith[k]) > 1e-9) {
      console.error(`threshold ${k}: page uses ${pageThr[k]}, boundary file was built with ${builtWith[k]}`); bad++;
    }
  }
  for (const k of Object.keys(pageThr)) {
    if (!(k in builtWith)) {
      console.error(`page CRIT has ${k} but the boundary file does not; the line may not use it`); bad++;
    }
  }
  // The hover readout runs on no code path either check above takes, so a
  // name that is never declared there, or a threshold left behind when the
  // rule moved, ships unseen: i/j were once undefined in it, and it kept
  // printing "L3-18, WQn-16.2" for a release after both floors moved. Drive
  // it directly and audit every number it puts on screen.
  {
    let html = '';
    byId.readout = new Proxy(any('el'), {
      get(t, k) { return k === 'innerHTML' ? html : t[k]; },
      set(t, k, v) { if (k === 'innerHTML') html = String(v); return true; },
    });
    const showTempIn = (lat, lon) =>
      vm.runInContext(`showTemp(${lat},${lon})`, sandbox, { timeout: 5000 });
    const probes = [[23.35, 116.68, 'Shantou'], [25.04, 121.56, 'Taipei'],
                    [6.24, -75.58, 'Medellin'], [40.0, -40.0, 'open ocean']];
    for (const [lat, lon, nm] of probes) {
      html = '';
      try { showTempIn(lat, lon); }
      catch (e) { console.error(`hover readout threw at ${nm}: ${e.constructor.name}: ${e.message}`); bad++; continue; }
      if (!html) { console.error(`hover readout wrote nothing at ${nm}`); bad++; continue; }
      if (/undefined|NaN/.test(html)) {
        console.error(`hover readout prints undefined/NaN at ${nm}`); bad++;
      }
      // Every ">= n C" floor it shows must be one the rule actually applies:
      // l1, l3 and wqn verbatim, or the coldest-month floor after the slide.
      const exact = new Set([pageThr.L1, pageThr.L3, pageThr.WQN]);
      for (const m of html.matchAll(/≥\s*\+?(\d+(?:\.\d+)?)\s*°C/g)) {
        const n = parseFloat(m[1]);
        if (exact.has(n)) continue;
        if (n <= pageThr.L2 + 1e-9 && n >= pageThr.L2 - 1.5) continue; // slid L2 floor
        console.error(`hover readout at ${nm} shows a ≥ ${n} °C floor that is in no CRIT entry`); bad++;
      }
      // the summary line restates the rule; it must not name a stale floor
      for (const m of html.matchAll(/(L1|L3|WQn)−(\d+(?:\.\d+)?)/g)) {
        const want = { L1: pageThr.L1, L3: pageThr.L3, WQn: pageThr.WQN }[m[1]];
        if (Math.abs(parseFloat(m[2]) - want) > 1e-9) {
          console.error(`hover readout at ${nm} restates ${m[1]}−${m[2]}, but CRIT says ${want}`); bad++;
        }
      }
    }
  }

  // The cool-wet gate is the one criterion with no single number behind it,
  // so its layer builds its field from a conjunction rather than from a
  // shipped plane. A wrong index or a dropped land test would tint a
  // plausible-looking map that cuts the wrong continent, and no other check
  // here would notice. Assert it fires where the rule says and nowhere else.
  {
    const gate = vm.runInContext(`(() => {
      tempLayer = 'tL7'; buildTempPyramid();
      const d = tempPyr[0], at = (la, lo) => {
        const i = Math.min(TEMP_ROWS-1, Math.max(0, Math.floor((90-la)/0.25)));
        const j = Math.min(TEMP_COLS-1, Math.max(0, Math.floor((lo+180)/0.25)));
        return d.data[i*TEMP_COLS+j];
      };
      let cut = 0, land = 0;
      const plane = TEMP_ROWS*TEMP_COLS;
      for (let k = 0; k < plane; k++) {
        if (TEMP_DATA.bio[plane+k] > 0.5) { land++; if (d.data[k] > 50) cut++; }
      }
      const pt = (la, lo) => gatedAt(la, lo);
      return { cut, land,
               taipei: at(25.03,121.57), keelung: at(25.13,121.74),
               ptTaipei: pt(25.03,121.57), ptKeelung: pt(25.13,121.74),
               ptShantou: pt(23.35,116.68), ptMedellin: pt(6.24,-75.58),
               ptFunchal: pt(32.65,-16.92), ptOcean: pt(0,-30) };
    })()`, sandbox, { timeout: 20000 });
    // Two different questions. The hover asks whether a POINT is gated, and
    // must match the builder's 2.5 arc-min decision. The layer shows the
    // SHARE of a 0.25 deg cell that is cut, and may be high where the point
    // is not: Medellin's own subcell is ungated while the ridges filling the
    // rest of its cell are cool and wet, which is the whole reason the page
    // ships the decision instead of recomputing it from a 0.25 deg mean.
    for (const [k, want] of [['ptTaipei', true], ['ptKeelung', true],
                             ['ptShantou', false], ['ptMedellin', false],
                             ['ptFunchal', false], ['ptOcean', false]]) {
      if (gate[k] !== want) {
        console.error(`gate at point ${k}: ${gate[k]}, expected ${want}; ` +
                      `the hover would ${want ? 'admit' : 'cut'} a site the rule does not`); bad++;
      }
    }
    for (const [k, min] of [['taipei', 50], ['keelung', 50]]) {
      if (!(gate[k] >= min)) {
        console.error(`cool-wet gate layer at ${k}: ${gate[k]}% cut, expected at least ${min}%`); bad++;
      }
    }
    // it exists to remove northern Taiwan, not to redraw the tropics
    const share = gate.land ? gate.cut/gate.land : 0;
    if (!(gate.cut > 0)) { console.error('cool-wet gate layer cuts nothing at all'); bad++; }
    if (share > 0.02) {
      console.error(`cool-wet gate cuts ${(share*100).toFixed(1)}% of land cells; ` +
                    `it is meant to be surgical, so this is a sign the ` +
                    `conjunction has become a disjunction`); bad++;
    }
  }

  // The readout used to score the four criteria on the 0.25 deg cell while
  // the map drew a line contoured on the 30 arc-sec field, so hovering
  // Medellin -- a city inside the green boundary -- returned NOT VIABLE.
  // The verdict now comes from the boundary itself. Check both halves: the
  // point test agrees with the field reports, and the words the user reads
  // agree with the point test.
  {
    let html = '';
    byId.readout = new Proxy(any('el'), {
      get(t, k) { return k === 'innerHTML' ? html : t[k]; },
      set(t, k, v) { if (k === 'innerHTML') html = String(v); return true; },
    });
    const sites = [[6.24, -75.58, 'Medellin', true], [3.44, -76.52, 'Cali', true],
                   [23.35, 116.68, 'Shantou', true], [-15.955, -5.718, 'Saint Helena', true],
                   [25.03, 121.57, 'Taipei', false], [25.13, 121.74, 'Keelung', false],
                   [-22.68, 14.53, 'Swakopmund', false], [30.43, -9.60, 'Agadir', false]];
    for (const [la, lo, nm, want] of sites) {
      const got = vm.runInContext(`insideLine(${la},${lo})`, sandbox, { timeout: 5000 });
      if (got !== want) {
        console.error(`drawn line puts ${nm} ${got ? 'in' : 'out'}; field reports say ` +
                      `${want ? 'in' : 'out'}`); bad++;
      }
      html = '';
      try { vm.runInContext(`showTemp(${la},${lo})`, sandbox, { timeout: 5000 }); }
      catch (e) { console.error(`readout threw at ${nm}: ${e.message}`); bad++; continue; }
      const says = /<b>Coconut: VIABLE<\/b>/.test(html) ? true
                 : /<b>Coconut: NOT VIABLE<\/b>/.test(html) ? false : null;
      if (says === null) { console.error(`readout gives no verdict at ${nm}`); bad++; }
      else if (says !== got) {
        console.error(`readout says ${says ? 'VIABLE' : 'NOT VIABLE'} at ${nm} but the ` +
                      `line puts it ${got ? 'inside' : 'outside'}; the page would ` +
                      `contradict what it draws`); bad++;
      }
    }
  }

  // Every check above exercises the coconut layers, which are a different
  // data set and render path from the world sunshine layer: G, pyr and
  // GlobalLayer rather than TEMP_DATA, tempPyr and TempLayer. A regression
  // in the sunshine path is invisible to all of them.
  {
    const sun = vm.runInContext(`(() => {
      const out = {};
      try {
        viewMode = 'world'; tempLayer = null; metric = 'strict'; period = 0;
        // Leaflet is stubbed here, so .addTo returns nothing and the two
        // canvas schedulers redraw() calls first would throw on the stub
        // rather than on anything real. Give them objects so the call
        // reaches the sunshine branch, which is what this block tests.
        tempCanvasLayer = tempCanvasLayer || { _schedule() {} };
        boundaryCanvasLayer = boundaryCanvasLayer || { _schedule() {} };
        if (!globalLayer || typeof globalLayer.redraw !== 'function')
          globalLayer = { redraw() {}, addTo() {} };
        redraw(); out.redrew = true;
      } catch (e) { out.redrawError = e.constructor.name + ': ' + e.message; }
      out.G = G ? G.length : 0;
      out.pyrLevels = pyr ? pyr.length : 0;
      out.layer = !!globalLayer;
      if (pyr && pyr[0] && pyr[0].data) {
        const d = pyr[0].data; let lo = Infinity, hi = -Infinity, nz = 0;
        for (let i = 0; i < d.length; i++) {
          if (d[i] < lo) lo = d[i]; if (d[i] > hi) hi = d[i]; if (d[i] > 0) nz++;
        }
        out.lo = lo; out.hi = hi; out.nonzero = nz; out.n = d.length;
      }
      try { out.scale = scale(); } catch (e) { out.scaleError = e.message; }
      for (const m of ['strict','clearish','sun','ghi']) {
        try { metric = m; buildPyramid(); }
        catch (e) { out['build_' + m] = e.constructor.name + ': ' + e.message; }
      }
      metric = 'strict';
      return out;
    })()`, sandbox, { timeout: 60000 });
    // redraw() ends in Leaflet calls this harness cannot satisfy, so only a
    // failure that is not the stub's missing methods counts against it
    if (sun.redrawError && !/is not a function/.test(sun.redrawError)) {
      console.error(`world sunshine: redraw() threw ${sun.redrawError}; ` +
                    `the sunshine section cannot draw`); bad++;
    }
    if (!sun.G) { console.error('world sunshine: global data never loaded (G empty)'); bad++; }
    if (sun.pyrLevels !== 5) {
      console.error(`world sunshine: pyramid has ${sun.pyrLevels} levels, expected 5`); bad++;
    }
    // Leaflet itself is stubbed in this harness, so the tile layer's wiring
    // (createTile, addTo, redraw) cannot be exercised here; what this block
    // covers is the data and pyramid the tiles are drawn from.
    if (sun.nonzero !== undefined && !(sun.nonzero > 1000)) {
      console.error(`world sunshine: pyramid base is blank (${sun.nonzero} non-zero of ${sun.n})`); bad++;
    }
    if (sun.hi !== undefined && !(sun.hi > 500 && sun.hi < 6000)) {
      console.error(`world sunshine: annual hours max ${sun.hi}, outside a sane range`); bad++;
    }
    for (const m of ['strict','clearish','sun','ghi']) {
      if (sun['build_' + m]) {
        console.error(`world sunshine: buildPyramid threw for ${m}: ${sun['build_' + m]}`); bad++;
      }
    }
    if (sun.scaleError) { console.error(`world sunshine: scale() threw ${sun.scaleError}`); bad++; }
  }

  if (st.oceanLand !== 0) {
    console.error(`mid-Atlantic land mask ${st.oceanLand}, expected 0; the ` +
                  `warmest-quarter criterion would bind over open water again`); bad++;
  }
  for (const k of want) if (!st.layers.includes(k)) { console.error(`button ${k} has no TEMP entry`); bad++; }

  // Bay block means are world-zoom only and currently off (BAY_AGG_WORLD).
  // Check both halves of that: the Bay view's own path must still work, and
  // the world-zoom draw and hover must agree with the flag -- when they
  // disagreed the map showed one product while the readout named another.
  const bay = vm.runInContext(`(() => ({
    dataLoaded: !!(typeof DATA !== 'undefined' && DATA && DATA.lat && DATA.lat.length),
    indexSize: (typeof bayIndex !== 'undefined' && bayIndex) ? bayIndex.size : -1,
    aggSize: (typeof bayAgg !== 'undefined' && bayAgg) ? bayAgg.size : -1,
    flag: typeof BAY_AGG_WORLD !== 'undefined' ? BAY_AGG_WORLD : 'absent',
    zoom: map.getZoom(),
    aggAtBay: bayAggAt(37.77, -122.42) === null,
    pixelAtBay: bayPixelAt(37.77, -122.42)
  }))()`, sandbox);
  if (bay.flag === 'absent') { console.error('BAY_AGG_WORLD is gone; the Bay/world scope rule is unguarded'); bad++; }
  else if (!bay.dataLoaded) { console.error('Bay data did not load; the checks below are vacuous'); bad++; }
  else {
    if (bay.indexSize <= 0) { console.error('Bay native pixel index is empty; the Bay view would have no data'); bad++; }
    if (bay.pixelAtBay < 0) { console.error('no Bay pixel found under San Francisco; Bay view hover is broken'); bad++; }
    if (!(bay.zoom >= 3 && bay.zoom <= 7)) {
      console.error(`stub zoom ${bay.zoom} is outside 3-7, so the aggregate checks prove nothing`); bad++;
    }
    if (bay.flag === false) {
      if (bay.aggSize !== 0) { console.error(`BAY_AGG_WORLD off but ${bay.aggSize} block means were built`); bad++; }
      if (!bay.aggAtBay) { console.error('BAY_AGG_WORLD off but hover still returns a Bay block mean; readout would name a different product than the map draws'); bad++; }
    } else {
      if (bay.aggSize === 0) { console.error('BAY_AGG_WORLD on but no block means were built'); bad++; }
      if (bay.aggAtBay) { console.error('BAY_AGG_WORLD on but hover returns no Bay block mean'); bad++; }
    }
  }

  if (bad) { console.error(`\nFAIL: ${bad} problem(s) in the coconut layer path.`); process.exit(1); }
  console.log(`OK: ${want.length} layer buttons wired, data loaded ` +
              `(planes ${st.planes}, bio ${st.bio}, boundary ${st.s0} parts), ` +
              `Funchal night minimum ${st.funchalNight} °C on land, mid-Atlantic masked off, ` +
              `${st.pockets} excluded pockets; Bay index ${bay.indexSize} px, block means ${bay.aggSize} (BAY_AGG_WORLD=${bay.flag}).`);
})();
