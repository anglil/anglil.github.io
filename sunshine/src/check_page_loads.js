// Execute index.html's top-level script with stubbed DOM/Leaflet.
//
// Parsing the file only proves it is syntactically valid. It does not catch a
// reference that runs before its declaration -- `const TEMP` is declared ~800
// lines below the code that wires the layer buttons, so reading it up there
// throws "Cannot access 'TEMP' before initialization" and kills the whole
// script at load: no layers, no working buttons. That shipped once because
// the only check was that the markup still contained the buttons.
//
// This runs the synchronous top level, which is where that class of failure
// lives. Network and rendering are stubbed; async work is left unresolved on
// purpose, so this says nothing about behaviour once data arrives.
//
//   node src/check_page_loads.js [path/to/index.html]

const fs = require('fs');
const path = require('path');
const vm = require('vm');

const file = process.argv[2] || path.join(__dirname, '..', 'index.html');
const html = fs.readFileSync(file, "utf8");
const HTML = html;
const scripts = [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)].map(m => m[1]);
if (!scripts.length) {
  console.error('no inline <script> found in', file);
  process.exit(1);
}

// One recursive stand-in: every property access and call returns another of
// the same, so arbitrarily deep chains (map.attributionControl.addAttribution)
// resolve without modelling Leaflet or the DOM.
const NUMISH = new Set(['x','y','lat','lng','width','height','top','left','right','bottom',
                        'zoom','length','size','offsetWidth','offsetHeight','clientWidth',
                        'clientHeight','devicePixelRatio']);
const STRISH = new Set(['textContent','innerHTML','value','id','className','href','src','type']);
function any(name='stub'){
  const f = function(){ return any(name); };
  return new Proxy(f, {
    get(t,k){
      if (k === Symbol.toPrimitive) return () => 0;
      if (k === Symbol.iterator) return function*(){};
      if (typeof k === 'symbol') return undefined;
      if (k === 'then') return undefined;              // not a thenable
      if (k === 'constructor') return Object;
      if (NUMISH.has(k)) return 0;
      if (STRISH.has(k)) return '';
      if (k === 'dataset') return {};
      if (k === 'style') return {};
      if (k === 'classList') return { add(){}, remove(){}, toggle(){}, contains:()=>false };
      if (k === 'children' || k === 'childNodes') return [];
      if (k === 'parentNode' || k === 'parentElement') return null;
      if (k === 'extend') return (o)=>{ const C=function(){}; C.prototype=o||{}; C.extend=()=>C; return C; };
      return any(k);
    },
    set(){ return true; },
    has(){ return true; },
    apply(){ return any(name); },
    construct(){ return any(name); },
  });
}
const el = () => any('el');
const Lstub = any('L');

const documentStub = new Proxy({}, {
  get(t, k) {
    // Must be non-empty: a forEach over an empty list never runs its callback,
    // so the very code most likely to touch a not-yet-initialised binding would
    // be skipped and the check would pass a page that is dead in a browser.
    if (k === 'querySelectorAll') return (sel) => elementsFor(sel);
    if (k === 'querySelector' || k === 'getElementById' || k === 'createElement') return () => el();
    if (k === 'body' || k === 'documentElement' || k === 'head') return el();
    if (k === 'addEventListener' || k === 'removeEventListener') return () => {};
    if (k === 'readyState') return 'complete';
    if (typeof k === 'symbol') return undefined;
    return () => el();
  },
  set() { return true; },
});

// Stand-ins carrying the data-* value the page switches on, taken from the
// real markup so the callbacks follow the same branches.
function elementsFor(sel){
  const attr = /\[data-([a-z]+)/.exec(sel || '');
  const key = attr ? attr[1] : (/#tempMetric/.test(sel || '') ? 't'
                              : /#metric/.test(sel || '') ? 'm' : null);
  let vals = [];
  if (key) {
    const re = new RegExp('data-' + key + '="([^"]+)"', 'g');
    vals = [...new Set([...HTML.matchAll(re)].map(m => m[1]))];
  }
  if (!vals.length) vals = ['', '', ''];
  return vals.map(v => {
    const e = any('el');
    return new Proxy(e, { get(t, k) { return k === 'dataset' ? (key ? { [key]: v } : {}) : t[k]; },
                          set() { return true; } });
  });
}

const sandbox = {
  console,
  L: Lstub,
  document: documentStub,
  navigator: { userAgent: 'node', language: 'en' },
  location: { href: 'https://example.invalid/sunshine/', search: '', hash: '' },
  devicePixelRatio: 1,
  requestAnimationFrame: () => 0,
  cancelAnimationFrame: () => {},
  setTimeout: () => 0,
  clearTimeout: () => {},
  setInterval: () => 0,
  clearInterval: () => {},
  matchMedia: () => ({ matches: false, addEventListener() {}, addListener() {} }),
  fetch: () => new Promise(() => {}),         // never settles: async paths stay parked
  atob: (s) => Buffer.from(s, 'base64').toString('binary'),
  btoa: (s) => Buffer.from(s, 'binary').toString('base64'),
  Blob: function () { return { stream: () => ({ pipeThrough: () => ({}) }) }; },
  Response: function () { return { arrayBuffer: () => new Promise(() => {}) }; },
  DecompressionStream: function () {},
  TextDecoder: typeof TextDecoder !== 'undefined' ? TextDecoder : function () { return { decode: () => '' }; },
  localStorage: { getItem: () => null, setItem() {}, removeItem() {} },
  Image: function () { return el(); },
  URL, URLSearchParams,
};
sandbox.window = sandbox;
sandbox.globalThis = sandbox;
vm.createContext(sandbox);

process.on('unhandledRejection', () => {});   // async stubs reject freely; not this check's business

let failed = 0;
scripts.forEach((src, i) => {
  try {
    vm.runInContext(src, sandbox, { filename: `${path.basename(file)}#script${i + 1}`, timeout: 20000 });
    console.log(`script ${i + 1}: top level ran clean (${src.split('\n').length} lines)`);
  } catch (e) {
    failed++;
    console.error(`script ${i + 1}: ${e.constructor.name}: ${e.message}`);
    const frame = String(e.stack || '').split('\n').find(l => l.includes('#script'));
    if (frame) console.error('   at', frame.trim());
  }
});
if (failed) {
  console.error(`\nFAIL: ${failed} script block(s) throw at load; the page would be dead in a browser.`);
  process.exit(1);
}
console.log('\nOK: every script block executes its top level without throwing.');
