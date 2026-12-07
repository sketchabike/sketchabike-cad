// Copyright (C) 2026 Reagen Ward
// SPDX-License-Identifier: GPL-2.0-or-later

// Sketch-A-Bike CAD in the browser: the page (PRD section 6.7).
//
// The page builds the form from params.json (FR-27), sends the form's values to the engine as
// they change, and shows what the bridge returns: the frame numbers, the problems and the
// Side, Chainstays and Seat stays drawings (FR-28), and the STL in the 3D tab (FR-29). It makes the PDF, the STL
// and the design file, and loads a design file, through the bridge too (FR-30), and keeps the
// form's values in localStorage (FR-31). It shows the "?" guide from guide.html and the
// footer's versions from version.json (FR-33). It has no geometry, validation or drawing
// logic of its own; its one check is the format check on autosaved values.
//
// The engine runs in a Web Worker (worker.js documents the messages). Page state:
//   <body data-engine="loading" | "ready" | "failed">  the engine (FR-32)
//   #drawing[data-update-id]    the id of the update whose result is shown
//   #drawing.stale              the input has problems, or the bridge failed: the drawings,
//                               3D model and numbers shown are the last valid ones, grayed
//   #drawing[aria-busy="true"]  an update is on its way
//   #view-3d[data-stl-id]       the id of the update whose STL the 3D view shows
//   #view-3d[data-triangles]    that STL's triangle count
//   #view-3d[aria-busy="true"]  the 3D view's STL is being made or drawn (#model-spinner)
//   #model-message              shown: the browser has no WebGL 2, so no 3D view (FR-29)
//   #file-problems              a refused load or download: a heading and the bridge's
//                               problems (it does not change what is valid)
//   #warnings                   the shown frame's design warnings, "Warning: <message>" each
//                               (FR-5): the frame is valid, so nothing is grayed
//   #cut-note                   the cut-to-fit notes (FR-20), one line each, on the drawing tabs
//   a download button's aria-busy="true"  its file is being made
// No error is swallowed (FR-32): a bridge traceback, a malformed reply, or any other
// unexpected error while updating, making a file, loading one, drawing the 3D view or showing
// a guide step shows on the page as "Internal error", with details. So does an error that no
// handler catches (in an event handler, a three.js callback or a promise), through the
// window's error and unhandledrejection events. An update's error grays the frame and
// disables the downloads; any other error leaves the frame's state as it was. A browser
// without WebGL 2 is not an error: the 3D pane says so plainly (#model-message). A guide or
// version.json that cannot load says so in its own place.
// The engine fails if the worker reports an error or crashes, or if it is not ready within
// the watchdog's limit. Retry starts a new worker.
//
// Test hooks, the only two:
//   ?engineTimeout=<seconds>  sets the watchdog's limit (default 180 s), so the browser tests
//                             can see a hung load fail quickly.
//   window.__stlRequests      the number of stl requests the page has sent to the engine, so
//                             the tests can see that none is sent while the 3D tab is closed
//                             and no STL download waits (FR-29).

const DEFAULT_TIMEOUT_S = 180;
const DEBOUNCE_MS = 150;
const STL_DELAY_MS = 400;             // FR-29: the 3D view asks for the STL this long after
                                      // the last valid update
const STORE_KEY = 'sabcad.values';  // FR-31
const REVOKE_MS = 60_000;             // a download's Blob URL outlives the browser's reading it
// The files the page makes (FR-30): the bridge op, its button, and what a refusal calls it.
const FILES = {
  pdf: {button: 'download-pdf', what: 'the PDF'},
  stl: {button: 'download-stl', what: 'the STL'},
  cutlist: {button: 'download-cutlist', what: 'the cut list'},
  save: {button: 'save-json', what: 'the design file'},
};
// FR-27: the core, not the page, judges what is typed. A number field sends a number only
// when its trimmed text is one; anything else goes as typed, "" included, so the core reports
// it in the validator's words. Number(text) alone would not do: Number("") is 0.
const NUMBER = /^[+-]?(\d+(\.\d*)?|\.\d+)([eE][+-]?\d+)?$/;
const LOAD_FAILED = 'The engine could not load.';
const CRASHED = 'The engine stopped unexpectedly.';

const $ = (id) => document.getElementById(id);
const element = (tag, properties = {}) => Object.assign(document.createElement(tag), properties);

function describe(error) {
  return error instanceof Error ? `${error.name}: ${error.message}` : String(error);
}

function watchdogSeconds() {
  const s = Number(new URLSearchParams(location.search).get('engineTimeout'));
  return Number.isFinite(s) && s > 0 ? s : DEFAULT_TIMEOUT_S;
}

// --- Engine (FR-26, FR-32) -----------------------------------------------------------------

// A request the engine will never answer: it stopped, or was not running.
class EngineStopped extends Error {
  name = 'EngineStopped';
}

class Engine {
  constructor() {
    this.state = null;
    this.worker = null;
    this.timer = null;
    this.nextId = 1;           // request ids increase for the page's life, across Retry
    this.pending = new Map();  // id -> {resolve, reject, bytes}
    this.onState = () => {};   // called with each new state
    this.onError = () => {};   // called with the detail of a message the page cannot handle
  }

  start() {
    this.stop('The engine was restarted.');
    this.show('loading');
    this.progress(null, null);
    const seconds = watchdogSeconds();
    this.timer = setTimeout(
      () => this.fail(`The engine was not ready after ${seconds} s.`), seconds * 1000);
    let worker;
    try {
      worker = new Worker('worker.js', {type: 'module'});
    } catch (error) {
      this.fail(`The engine worker could not start: ${describe(error)}`);
      return;
    }
    const current = () => worker === this.worker;  // ignore a stopped worker's last words
    worker.onmessage = (event) => {
      if (!current()) return;
      try {
        this.receive(event.data);
      } catch (error) {
        this.onError(describe(error));
      }
    };
    worker.onerror = (event) => {
      event.preventDefault();
      if (current()) {
        this.fail(`The engine worker failed${event.message ? `: ${event.message}` : '.'}`);
      }
    };
    worker.onmessageerror = () => current() && this.fail('A message from the engine was unreadable.');
    this.worker = worker;
  }

  // A stopped worker answers nothing more, so every request still waiting has failed.
  stop(reason) {
    clearTimeout(this.timer);
    this.timer = null;
    if (this.worker) this.worker.terminate();
    this.worker = null;
    const waiting = [...this.pending.values()];
    this.pending.clear();
    for (const request of waiting) request.reject(new EngineStopped(reason));
  }

  // Send a bridge request {op, ...fields}. Resolves with the reply ({id, ok, ...}, plus
  // `bytes`, a Uint8Array, when the reply names a file); rejects with EngineStopped if the
  // engine stops first. Requests sent while the engine loads wait for it.
  request(op, fields = {}) {
    if (!this.worker) return Promise.reject(new EngineStopped('The engine is not running.'));
    const id = this.nextId++;
    return new Promise((resolve, reject) => {
      this.pending.set(id, {resolve, reject, bytes: null});
      this.worker.postMessage({type: 'request', ...fields, id, op});
    });
  }

  receive(message) {
    switch (message.type) {
      case 'progress':
        if (this.state === 'loading') this.progress(message.loaded, message.total);
        break;
      case 'ready':
        clearTimeout(this.timer);
        $('engine-version').textContent = `Engine: ${message.version}`;
        this.show('ready');
        break;
      case 'failed':
        this.fail(message.message);
        break;
      case 'file':
        this.waiting(message.id).bytes = message.bytes;
        break;
      case 'reply': {
        const request = this.waiting(message.reply.id);
        this.pending.delete(message.reply.id);
        request.resolve(request.bytes ? {...message.reply, bytes: request.bytes} : message.reply);
        break;
      }
      default:
        this.fail(`Unknown message from the engine: ${message.type}`);
    }
  }

  waiting(id) {
    const request = this.pending.get(id);
    if (!request) throw new Error(`The engine answered request ${id}, which is not waiting.`);
    return request;
  }

  fail(detail) {
    if (this.state === 'failed') return;
    const headline = this.state === 'ready' ? CRASHED : LOAD_FAILED;
    this.stop(headline);
    $('engine-failure').textContent = headline;
    $('engine-error').textContent = detail;
    this.show('failed');
  }

  show(state) {
    this.state = state;
    document.body.dataset.engine = state;
    this.onState(state);
  }

  // Bytes received of the total; an indeterminate bar while either is unknown.
  progress(loaded, total) {
    const bar = $('engine-progress');
    if (total > 0) {
      bar.max = total;
      bar.value = Math.min(loaded, total);
    } else {
      bar.removeAttribute('value');
    }
  }
}

// --- Form (FR-27) ----------------------------------------------------------------------------

const isNumber = (p) => !p.choices && typeof p.default === 'number';
const slug = (text) => text.toLowerCase().replace(/[^a-z0-9]+/g, '-');

// One field per parameter of params.json (from sabcad.params, the one source), in its
// group. Each group is a <details id="group-<slug>">, open, except the Tapers and Curves
// groups (closed: most designs leave them as they are); each field is
// <input|select id="param-<name>" name="<name>">, labeled as the form labels it. Those two
// groups are grids, one row per tube (Tapers) or per tube and bend point (Curves) (FR-33).
const CLOSED_GROUPS = ['Tapers', 'Curves'];
const TAPER_COLUMNS = ['Tapered end', 'End Ø (mm)', 'Taper length (mm)'];
const CURVE_COLUMNS = ['Position (mm)', 'Offset (mm)', 'Plane (deg)', 'Radius (mm)'];

class Form {
  constructor(root, {params, groups, migration_fills: fills}) {
    this.params = params;
    this.fills = fills;
    this.fields = new Map();
    root.replaceChildren(...groups.map(
      (group) => this.group(group, params.filter((p) => p.group === group))));
    this.set(this.defaults());
  }

  defaults() {
    return Object.fromEntries(this.params.map((p) => [p.name, p.default]));
  }

  group(name, params) {
    const details = element('details', {
      className: 'group', id: `group-${slug(name)}`, open: !CLOSED_GROUPS.includes(name)});
    details.dataset.group = name;
    const grids = {
      Tapers: () => this.gridRows(params, 'taper', TAPER_COLUMNS, / tapered end$/),
      Curves: () => this.gridRows(params, 'curve', CURVE_COLUMNS, / position$/),
    };
    const rows = name in grids ? grids[name]() : params.map((p) => this.field(p));
    details.append(element('summary', {textContent: name}), ...rows);
    return details;
  }

  // A grid group (Tapers, Curves): column headers, then a row per tube (or per tube and
  // point) holding the group's params, `columns.length` to a row in the order of `columns`.
  // `kind` is the CSS prefix ("taper", "curve"); `strip` takes the first param's column off
  // its label to leave the row's name. Each cell carries its column's name for a phone, where
  // the headers are hidden and the cells stack under the row's name. A control is named by
  // its parameter's full label.
  gridRows(params, kind, columns, strip) {
    const heads = element('div', {className: `${kind}-heads`});
    heads.setAttribute('aria-hidden', 'true');
    heads.append(element('span'),
                 ...columns.map((text) => element('span', {textContent: text})));
    const rows = [];
    for (let i = 0; i < params.length; i += columns.length) {
      const row = element('div', {className: `${kind}-row`});
      row.append(element('span', {
        className: `${kind}-name`, textContent: params[i].label.replace(strip, '')}));
      params.slice(i, i + columns.length).forEach((p, column) => {
        const input = this.control(p);
        input.setAttribute('aria-label', p.label);
        const cell = element('div', {
          className: `${kind}-cell ${p.choices ? 'choice' : 'number'}`});
        cell.append(element('span', {className: `${kind}-cap`, textContent: columns[column]}),
                    input);
        row.append(cell);
      });
      rows.push(row);
    }
    const grid = element('div', {className: `${kind}-grid`});
    grid.append(heads, ...rows);
    return [grid];
  }

  // The input or list for one parameter, registered under its name.
  control(p) {
    const id = `param-${p.name}`;
    let input;
    if (p.choices) {
      input = element('select');
      // Each entry shows its choice's label and holds the choice (FR-15b).
      input.append(...p.choices.map((c, i) => element('option', {
        value: c, textContent: p.choice_labels[i]})));
    } else {
      input = element('input', {type: 'text', autocomplete: 'off', spellcheck: false});
      if (isNumber(p)) {
        input.inputMode = 'decimal';
        // The range, then the parameter's hint, if any, on its own line (FR-15b).
        const range = `${p.minimum} to ${p.maximum} ${p.unit}, in steps of ${p.step}`;
        input.title = p.hint ? `${range}\n${p.hint}` : range;
      }
    }
    Object.assign(input, {id, name: p.name});
    this.fields.set(p.name, input);
    return input;
  }

  field(p) {
    const input = this.control(p);
    const id = input.id;
    const kind = p.choices ? 'choice' : isNumber(p) ? 'number' : 'wide';
    const row = element('div', {className: `field ${kind}`});
    row.append(element('label', {htmlFor: id, textContent: p.unit ? `${p.label} (${p.unit})` : p.label}),
               input);
    return row;
  }

  // Show values: numbers to two decimals, text as it is. A number with more decimals (an
  // autosaved value, FR-31) shows in full: rounding it would hide its fault from the core.
  set(values) {
    for (const [name, value] of Object.entries(values)) {
      const fixed = typeof value === 'number' ? value.toFixed(2) : null;
      this.fields.get(name).value = fixed === null ? value
        : Number(fixed) === value ? fixed : String(value);
    }
  }

  // The values to send: what each field holds (see NUMBER).
  values() {
    return Object.fromEntries(this.params.map((p) => {
      const text = this.fields.get(p.name).value;
      if (!isNumber(p) || !NUMBER.test(text.trim())) return [p.name, text];
      const number = Number(text.trim());
      return [p.name, Number.isFinite(number) ? number : text];  // JSON has no Infinity
    }));
  }
}

// --- Drawing views (FR-28) -------------------------------------------------------------------

// On screen a line keeps its look at any zoom: its PDF width and dashes in mm (FR-21) are
// drawn as LINE_PX_PER_MM pixels per mm (the 0.35 mm outline as 1.4 px). At 1:1 most lines
// would be thinner than a pixel. Each width or dash pattern the drawings use gets one rule
// in #line-weights; the SVG itself is not changed.
const LINE_PX_PER_MM = 4;
const LINE_STYLES = ['stroke-width', 'stroke-dasharray'];
const lineRules = new Set();

function lineWeights(svg) {
  const sheet = $('line-weights').sheet;
  for (const name of LINE_STYLES) {
    for (const e of svg.querySelectorAll(`[${name}]`)) {
      const mm = e.getAttribute(name);
      const sizes = mm.trim().split(/[\s,]+/);
      if (lineRules.has(`${name}=${mm}`) || !sizes.every((n) => NUMBER.test(n))) continue;
      lineRules.add(`${name}=${mm}`);
      const px = sizes.map((n) => `${Number(n) * LINE_PX_PER_MM}px`).join(' ');
      sheet.insertRule(`.svg-view [${name}="${mm}"] { ${name}: ${px}; }`);
    }
  }
}

// On screen a label is never less than LABEL_MIN_PX tall, so the dimensions read at the
// whole-drawing view; once zoomed in far enough, it shows at its true size, its font-size in
// mm (FR-28). Each font size the drawings use gets one rule in #label-sizes: the larger of
// that size and the view's --label-min, which is LABEL_MIN_PX in the drawing's mm at the
// current zoom (SvgView.relabel). A larger font size lays the text out from the same anchor
// (x by its text-anchor, y on its baseline), so each label grows about its own anchor point.
// The SVG itself is not changed.
// Only a font-size written as a plain number (view_svg writes its shortest form, e.g. "3.5")
// reaches CSS: the selector must repeat the attribute's text to match it, and the size is the
// number itself, finite and positive.
const LABEL_MIN_PX = 9;
const labelRules = new Set();

function labelSizes(svg) {
  const sheet = $('label-sizes').sheet;
  for (const e of svg.querySelectorAll('[font-size]')) {
    const written = e.getAttribute('font-size');
    const mm = Number(written);
    if (labelRules.has(written) || !NUMBER.test(written) || !(mm > 0 && Number.isFinite(mm))) {
      continue;
    }
    labelRules.add(written);
    sheet.insertRule(`.svg-view [font-size="${written}"] `
                     + `{ font-size: max(${mm}px, calc(var(--label-min, 0) * 1px)); }`);
  }
}

const middle = (points) => ({x: (points[0].x + points[1].x) / 2, y: (points[0].y + points[1].y) / 2});
const spread = (points) => Math.hypot(points[0].x - points[1].x, points[0].y - points[1].y);

// One drawing view (the Side, Chainstays or Seat stays tab): the bridge's SVG, shown as it comes. The wheel or a pinch
// zooms about the pointer, dragging pans, fit() shows the whole drawing again. A view the
// user chose is kept when a new drawing comes. The labels' smallest size follows every zoom,
// Reset view, new drawing and change of the view's size, which includes the view being shown.
class SvgView {
  constructor(host) {
    this.host = host;
    this.svg = null;
    this.whole = null;   // the drawing's own viewBox
    this.chosen = null;  // the user's view {x, y, w, h}, or null for the whole drawing
    this.pointers = new Map();
    new ResizeObserver(() => this.relabel()).observe(host);
    host.addEventListener('wheel', (e) => this.wheel(e), {passive: false});
    host.addEventListener('pointerdown', (e) => this.down(e));
    host.addEventListener('pointermove', (e) => this.move(e));
    host.addEventListener('pointerup', (e) => this.pointers.delete(e.pointerId));
    host.addEventListener('pointercancel', (e) => this.pointers.delete(e.pointerId));
  }

  show(markup) {
    const parsed = new DOMParser().parseFromString(markup, 'image/svg+xml');
    const root = parsed.documentElement;
    if (root.localName !== 'svg' || parsed.getElementsByTagName('parsererror').length) {
      throw new Error('The drawing from the engine is not valid SVG.');
    }
    this.whole = root.getAttribute('viewBox');
    this.svg = document.importNode(root, true);
    lineWeights(this.svg);
    labelSizes(this.svg);
    if (this.chosen) this.choose(this.chosen);
    this.host.replaceChildren(this.svg);
    this.relabel();
  }

  fit() {
    this.chosen = null;
    if (!this.svg) return;
    this.svg.setAttribute('viewBox', this.whole);
    this.relabel();
  }

  // The drawing's transform to the screen, or null while the view has none: hidden,
  // unrendered or of no size. Such a view has no scale, so it is not zoomed, panned or
  // relabeled until it is shown.
  screenMatrix() {
    const ctm = this.svg.getScreenCTM();
    return ctm && Math.hypot(ctm.a, ctm.b) > 0 ? ctm : null;
  }

  // Set --label-min (see labelSizes) for the view's current scale: the length on screen of one
  // drawing mm, whatever the transform. Without a scale, --label-min stays as it is.
  relabel() {
    if (!this.svg || this.host.clientWidth === 0) return;
    const ctm = this.screenMatrix();
    if (!ctm) return;
    this.host.style.setProperty('--label-min', String(LABEL_MIN_PX / Math.hypot(ctm.a, ctm.b)));
  }

  box() {
    const [x, y, w, h] = this.svg.getAttribute('viewBox').trim().split(/[\s,]+/).map(Number);
    return {x, y, w, h};
  }

  choose(box) {
    this.chosen = box;
    this.svg.setAttribute('viewBox', `${box.x} ${box.y} ${box.w} ${box.h}`);
  }

  // Zoom by `factor` (below 1 zooms in) about a point on screen, which stays where it is.
  zoom(factor, clientX, clientY) {
    const ctm = this.screenMatrix();
    if (!ctm) return;
    const b = this.box();
    const wholeWidth = Number(this.whole.trim().split(/[\s,]+/)[2]);
    const width = Math.min(Math.max(b.w * factor, wholeWidth / 100), wholeWidth * 4);
    const f = width / b.w;
    const p = new DOMPoint(clientX, clientY).matrixTransform(ctm.inverse());
    this.choose({x: p.x - (p.x - b.x) * f, y: p.y - (p.y - b.y) * f, w: b.w * f, h: b.h * f});
    this.relabel();
  }

  // Move the drawing by (dx, dy) screen pixels.
  pan(dx, dy) {
    const ctm = this.screenMatrix();
    if (!ctm) return;
    const scale = ctm.a;  // pixels per drawing unit
    const b = this.box();
    this.choose({...b, x: b.x - dx / scale, y: b.y - dy / scale});
  }

  wheel(event) {
    if (!this.svg) return;
    event.preventDefault();
    const pixels = event.deltaY * [1, 16, this.host.clientHeight][event.deltaMode];
    // A trackpad pinch arrives as a wheel event with ctrlKey and small steps.
    this.zoom(Math.exp(pixels * (event.ctrlKey ? 0.01 : 0.002)), event.clientX, event.clientY);
  }

  down(event) {
    if (!this.svg || (event.pointerType === 'mouse' && event.button !== 0)) return;
    this.host.setPointerCapture(event.pointerId);
    this.pointers.set(event.pointerId, {x: event.clientX, y: event.clientY});
  }

  move(event) {
    const last = this.pointers.get(event.pointerId);
    if (!last || !this.svg) return;
    const before = [...this.pointers.values()];
    this.pointers.set(event.pointerId, {x: event.clientX, y: event.clientY});
    const after = [...this.pointers.values()];
    if (after.length === 1) {
      this.pan(event.clientX - last.x, event.clientY - last.y);
    } else if (after.length === 2 && spread(after) > 0) {  // pinch: follow the fingers
      const [from, to] = [middle(before), middle(after)];
      this.pan(to.x - from.x, to.y - from.y);
      this.zoom(spread(before) / spread(after), to.x, to.y);
    }
  }
}

// --- Autosave (FR-31) -----------------------------------------------------------------------

// After every change the form's values are kept in localStorage under STORE_KEY, valid or
// not, and they are put back when the page loads. Storage that fails (blocked, or full) only
// turns autosave off, with a note giving the cause on hover; the page works on.
const autosave = {
  // The stored values if they pass the format check (see fits), else null. Values that fail
  // it are dropped, with a note.
  restore(params, fills) {
    let text;
    try {
      text = localStorage.getItem(STORE_KEY);
    } catch (error) {
      this.off(error);
      return null;
    }
    if (text === null) return null;
    let values;
    try {
      values = JSON.parse(text);
    } catch {
      values = undefined;  // not JSON: unreadable, as below
    }
    values = upgradeAutosave(params, fills, values);
    if (fits(params, values)) return values;
    $('note-unreadable').hidden = false;
    return null;
  },

  save(values) {
    try {
      localStorage.setItem(STORE_KEY, JSON.stringify(values));
      $('note-autosave-off').hidden = true;
    } catch (error) {
      this.off(error);
    }
  },

  off(error) {
    const note = $('note-autosave-off');
    note.title = describe(error);
    note.hidden = false;
  },
};

// Autosaved values of an older format become the current set, as the core migrates a design
// file of that version (FR-13, design_io): a chain of upgrades, oldest first. A set is
// upgraded only if it is exactly the parameters of its format (every one but those of the
// inputs added since, and nothing else); it then goes through every upgrade from there on.
// The key names come from params and the values filled from fills (params.json's
// migration_fills, the core's frozen table, the same one its migrations use, keyed by the
// version that added the input): never from the defaults, which may change without reshaping
// a saved design. The inputs of a group an upgrade adds, or, for an input added to an
// existing group, the one name an upgrade lists. Any other values are returned as they are,
// for fits to judge.
//   Version 4 -> 5 adds the Tapers group: per tube its tapered end and a length of 0 (fills),
//     and its outside diameter as stored (a number or the text typed) as the end diameter.
//   Version 5 -> 6 adds the Curves group: every key as it was in version 6 (offsets 0, no bend).
//   Version 6 -> 7 adds ss_wrap_radius, in the Rear triangle group (30).
//   Version 7 -> 8 adds rear_tire_width, in the Rear triangle group (25).
const UPGRADES = [
  {version: 5, adds: (p) => p.group === 'Tapers', fill: (p, values, fills) => {
    if (p.name.endsWith('_taper_od')) return values[p.name.replace(/_taper_od$/, '_od')];
    return fills[p.name];
  }},
  {version: 6, adds: (p) => p.group === 'Curves', fill: (p, values, fills) => fills[p.name]},
  {version: 7, adds: (p) => p.name === 'ss_wrap_radius', fill: (p, values, fills) => fills[p.name]},
  {version: 8, adds: (p) => p.name === 'rear_tire_width', fill: (p, values, fills) => fills[p.name]},
];

function upgradeAutosave(params, fills, values) {
  if (typeof values !== 'object' || values === null || Array.isArray(values)) return values;
  for (let first = 0; first < UPGRADES.length; first++) {
    const newer = UPGRADES.slice(first).map((u) => u.adds);
    const old = params.filter((p) => !newer.some((adds) => adds(p)));
    if (Object.keys(values).length !== old.length
        || !old.every((p) => Object.hasOwn(values, p.name))) {
      continue;
    }
    let upgraded = {...values};
    for (const {version, adds, fill} of UPGRADES.slice(first)) {
      const added = params.filter(adds);
      upgraded = {...upgraded, ...Object.fromEntries(
        added.map((p) => [p.name, fill(p, upgraded, fills[version])]))};
    }
    return upgraded;
  }
  return values;
}

// The format check on autosaved values, not validation: the same names as the parameters',
// and each value of the field's kind: for a number field a finite number, or the text that
// was typed; for a text field text; for a choice one of the choices. The core judges the
// values once the engine is ready.
function fits(params, values) {
  if (typeof values !== 'object' || values === null || Array.isArray(values)) return false;
  return Object.keys(values).length === params.length && params.every((p) => {
    if (!Object.hasOwn(values, p.name)) return false;
    const value = values[p.name];
    if (p.choices) return p.choices.includes(value);
    if (isNumber(p)) return Number.isFinite(value) || typeof value === 'string';
    return typeof value === 'string';
  });
}

// --- STL (FR-29, FR-30): one cache, shared by the STL download and the 3D tab -----------------

// The newest STL made, with the id of the update whose values it was made from:
//   stl.updateId, stl.file, stl.bytes  the cache; updateId is null while there is none, or
//                                      when it was made for values no shown update had
//   stl.cached(updateId)        the cached STL as a reply {ok: true, file, bytes} if it was
//                               made for that update, else null
//   stl.make(values, updateId)  asks the engine for the STL of `values`, the values of update
//                               `updateId` (null if none). It resolves with the reply to the
//                               newest STL request (FR-28): the worker drops a waiting request
//                               when a newer one comes (superseded), and the newer one's reply
//                               answers both, so a superseded reply never reaches a caller.
//                               While the newest request is for the same update and on its
//                               way, it answers this call too, and nothing is sent. A file
//                               made is cached. It rejects with EngineStopped if the engine
//                               stops.
//   stl.latestFor               the update id the newest request was made for
// currentUpdate() gives the update id for the form's values. Every stl request goes through
// stl.make, so that the newest one is known.
class StlCache {
  constructor() {
    this.updateId = null;
    this.file = null;
    this.bytes = null;
    this.latest = null;     // the newest request's promise
    this.latestFor = null;
    this.waiting = false;   // the newest request is on its way
  }

  cached(updateId) {
    if (updateId === null || updateId !== this.updateId) return null;
    return {ok: true, file: this.file, bytes: this.bytes};
  }

  make(values, updateId) {
    if (this.waiting && updateId !== null && updateId === this.latestFor) return this.latest;
    window.__stlRequests += 1;
    const request = engine.request('stl', {values}).then((reply) => {
      if (newest('stl', reply)) {
        if (reply.ok && typeof reply.file === 'string' && reply.bytes instanceof Uint8Array) {
          Object.assign(this, {updateId, file: reply.file, bytes: reply.bytes});
        }
        return reply;
      }
      // The worker answers a newer request in this one's place. Every stl request goes
      // through here, so the newest one is a newer one; an answer for none is an error.
      if (this.latest !== request) return this.latest;
      throw new Error(`The engine's stl reply ${reply.id} is superseded or out of date, but `
                      + 'no newer stl request was sent.');
    });
    const settled = () => {
      if (this.latest === request) this.waiting = false;
    };
    request.then(settled, settled);
    Object.assign(this, {latest: request, latestFor: updateId, waiting: true});
    return request;
  }
}

// --- 3D view (FR-29) ---------------------------------------------------------------------------

// The 3D tab shows the STL of the update the drawing shows, while that update is valid and
// the form still holds its values (currentUpdate()). The STL comes from the cache it shares
// with the STL download, which asks the engine only when it has none for that update. While
// the tab is open, the view follows the drawing: STL_DELAY_MS after each valid update, and at
// once when the tab opens. Nothing is asked for while the tab is closed.
// When the tab first opens, three.js (model.js) loads and the browser is checked for WebGL 2,
// before any STL is asked for. Without WebGL 2 the pane says so in one plain line, and the
// view asks for no STL for the rest of the page's life (FR-29). A failed load is tried again
// when the tab opens again.
// FR-28: an STL that comes back for values no longer shown is not drawn; the view only ever
// shows the model of the update shown, and asks again for the current one if need be. An STL
// that cannot be made or drawn shows its problems or "Internal error", like a download's; the
// view asks again at the next valid update, or when the tab opens again.
class ModelPane {
  constructor(host) {
    this.host = host;
    this.spinner = host.querySelector('.spinner');
    this.message = host.querySelector('.model-message');
    this.loading = null;   // model.js loading, then its ModelView class, or null without WebGL 2
    this.noWebGL2 = false;  // the browser has been found to lack WebGL 2
    this.view = null;      // a ModelView, made when the first model is drawn
    this.shownId = null;   // the update whose model is drawn
    this.asking = false;   // the view's STL is being made or drawn
    this.timer = null;
  }

  get open() {
    return !this.host.hidden;
  }

  // model.js's ModelView once it has loaded and the browser has WebGL 2; null without WebGL 2,
  // which the pane then says. The answer is kept; a failed load is forgotten, to be tried again.
  drawer() {
    if (!this.loading) {
      this.loading = import('./model.js').then((model) => {
        if (model.hasWebGL2()) return model.ModelView;
        this.noWebGL2 = true;
        this.message.hidden = false;
        return null;
      });
      this.loading.catch(() => {
        this.loading = null;
      });
    }
    return this.loading;
  }

  opened() {
    this.drawer().catch(() => {});  // a failure shows where it is awaited, in refresh()
    this.refresh();
  }

  closed() {
    clearTimeout(this.timer);
  }

  // A valid update is shown: its model follows, STL_DELAY_MS later, if the tab is open.
  later() {
    clearTimeout(this.timer);
    if (this.open) this.timer = setTimeout(() => this.refresh(), STL_DELAY_MS);
  }

  fit() {
    this.view?.fit();
  }

  async refresh() {
    clearTimeout(this.timer);
    if (!this.open || this.asking || this.noWebGL2 || engine.state !== 'ready') return;
    if (currentUpdate() === null || currentUpdate() === this.shownId) return;
    this.asking = true;
    this.busy(true);
    let again = false;  // what is to be shown changed while this was asked for: look again
    try {
      const ModelView = await this.drawer();
      if (!ModelView) return;  // no WebGL 2: the pane says so, and no STL is asked for
      const id = currentUpdate();
      if (id === null || id === this.shownId) return;
      let reply = stl.cached(id);
      if (!reply) {
        reply = await stl.make(form.values(), id);
        // A newer stl request was sent after this one: a download's, for values no shown
        // update has yet. If the worker dropped this request, the reply is the newer
        // request's STL, which its requester shows; if not, this update's STL is now in the
        // cache. Either way, look again: the cache has it, or it is asked for again.
        if (stl.latestFor !== id) {
          again = true;
          return;
        }
        if (!answered('stl', reply, `Could not make ${FILES.stl.what}:`)) return;
        if (typeof reply.file !== 'string' || !(reply.bytes instanceof Uint8Array)) {
          throw malformed('stl', reply);
        }
      }
      if (currentUpdate() !== id) {  // the values changed meanwhile
        again = true;
        return;
      }
      this.view ??= new ModelView(this.host);
      const triangles = this.view.show(reply.bytes);
      this.shownId = id;
      Object.assign(this.host.dataset, {stlId: id, triangles});
    } catch (error) {
      if (!(error instanceof EngineStopped)) fileFailed(describe(error));
    } finally {
      this.asking = false;
      this.busy(false);
      if (again) this.refresh();
    }
  }

  busy(on) {
    this.host.setAttribute('aria-busy', String(on));
    this.spinner.hidden = !on;
  }
}

// --- The page ----------------------------------------------------------------------------------

window.__stlRequests = 0;  // a test hook (see the top of this file)
const engine = new Engine();
const stl = new StlCache();
const drawing = $('drawing');
// The drawing tabs, keyed as the bridge's update reply names their SVGs (`<tab>_svg`).
const views = Object.fromEntries(['side', 'chainstays', 'seatstays']
  .map((name) => [name, new SvgView($(`view-${name}`))]));
const model = new ModelPane($('view-3d'));
// What the view bar's hint says for each tab.
const HINTS = {
  side: 'Wheel or pinch to zoom, drag to pan',
  chainstays: 'Wheel or pinch to zoom, drag to pan',
  seatstays: 'Wheel or pinch to zoom, drag to pan',
  '3d': 'Drag to turn, wheel or pinch to zoom, right-drag to pan',
};
const tabs = [...document.querySelectorAll('#drawing [role="tab"]')];
const menu = $('menu');
let form = null;
let valid = false;       // the result shown is a valid frame's
let shownValues = null;  // the values of the update whose result is shown, as JSON
let frameError = null;   // the frame's internal error (an update failed), or null
let fileError = null;    // a file request's or the guide's internal error, or null; the
                         // frame is unaffected
let debounce = null;
let inFlight = 0;        // updates on their way

// FR-28: the drawing follows the newest values typed. Request ids increase; for each op the
// page keeps the id of the last reply it applied, and drops older replies and superseded ones.
const applied = {update: 0, stl: 0};

function newest(op, reply) {
  if (reply.superseded || !(reply.id > applied[op])) return false;
  applied[op] = reply.id;
  return true;
}

// The id of the update whose result is shown, if that result is valid and the form still
// holds the values it was made from; else null. A file made for that update is current.
function currentUpdate() {
  return valid && shownValues === JSON.stringify(form.values()) ? applied.update : null;
}

function scheduleUpdate() {
  clearTimeout(debounce);
  debounce = setTimeout(sendUpdate, DEBOUNCE_MS);
}

// Send the form's values now. Before the engine is ready nothing is sent: the engine sends
// for itself once it is (see engine.onState).
async function sendUpdate() {
  clearTimeout(debounce);
  if (!form || engine.state !== 'ready') return;
  busy(+1);
  try {
    const values = form.values();
    showUpdate(await engine.request('update', {values}), values);
  } catch (error) {
    // A stopped engine shows its own failure, and sends again once ready.
    if (!(error instanceof EngineStopped)) internalError(describe(error));
  } finally {
    busy(-1);
  }
}

function busy(change) {
  inFlight += change;
  drawing.setAttribute('aria-busy', String(inFlight > 0));
}

// An update reply as the bridge writes it: {id, ok: false, error} and nothing else (a
// traceback: an update with problems still answers ok), or {ok: true, numbers_text, problems,
// warnings, notes} with both drawings when there are no problems. Warnings are message strings, and
// only a valid frame has any. A superseded reply never comes here (see newest).
const FAILED_UPDATE_KEYS = ['id', 'ok', 'error'];

function wellFormed(reply) {
  if (!reply.ok) {
    return typeof reply.error === 'string'
      && Object.keys(reply).every((key) => FAILED_UPDATE_KEYS.includes(key));
  }
  if (typeof reply.numbers_text !== 'string' || !Array.isArray(reply.problems)) return false;
  if (!Array.isArray(reply.warnings) || !reply.warnings.every((w) => typeof w === 'string')) {
    return false;
  }
  if (!Array.isArray(reply.notes) || !reply.notes.every((n) => typeof n === 'string')) {
    return false;
  }
  if (reply.problems.length > 0) return reply.warnings.length === 0 && reply.notes.length === 0;
  return Object.keys(views).every((name) => typeof reply[`${name}_svg`] === 'string');
}

// Show an update's result, for the values it was sent with. Anything it cannot show throws,
// and sendUpdate shows that as an internal error.
// The numbers, one block for each line, so that a column break never falls between the two
// visual lines of a row too long for its column (FR-28). The blocks are separated by the text's
// own line breaks, so the element's text is the core's numbers text exactly.
function showNumbers(text) {
  $('numbers').replaceChildren(...text.split('\n').flatMap((line, i) => {
    const row = document.createElement('span');
    row.className = 'number-row';
    row.textContent = line;
    return i ? ['\n', row] : [row];
  }));
}

function showUpdate(reply, values) {
  if (!newest('update', reply)) return;
  drawing.dataset.updateId = reply.id;
  shownValues = JSON.stringify(values);
  if (!wellFormed(reply)) {
    throw new Error(`The engine's update reply is malformed: ${JSON.stringify(reply)}`);
  }
  if (!reply.ok) {
    internalError(reply.error);
  } else if (reply.problems.length) {
    showResult({problems: reply.numbers_text});
  } else {
    for (const [name, view] of Object.entries(views)) view.show(reply[`${name}_svg`]);
    showNumbers(reply.numbers_text);
    showResult({warnings: reply.warnings, notes: reply.notes});
    model.later();
  }
}

function internalError(detail) {
  showResult({error: detail});
}

// The cut-to-fit notes of the shown frame (FR-20) belong to the drawings: hidden on the 3D tab
// and when there are none, a refused design or an error included.
let cutNotes = [];
let shownView = 'side';

// The problems (the core's text, in red) or an internal error (FR-32: a traceback from the
// bridge, or an error of the page's own, under Details); neither means the frame is valid.
// A valid frame may have design warnings (FR-5), in amber, as the core words them for the PDF;
// any other result clears them.
function showResult({problems = null, error = null, warnings = [], notes = []}) {
  cutNotes = notes;
  showCutNote();
  $('problems').textContent = problems ?? '';
  $('problems').hidden = problems === null;
  $('warnings').textContent = warnings.map((w) => `Warning: ${w}`).join('\n');
  $('warnings').hidden = warnings.length === 0;
  frameError = error;
  showInternalError();
  valid = problems === null && error === null;
  drawing.classList.toggle('stale', !valid);
  updateButtons();
}

function showCutNote() {
  $('cut-note').textContent = cutNotes.join('\n');
  $('cut-note').hidden = cutNotes.length === 0 || shownView === '3d';
}

// "Internal error" (FR-32), with the frame's error and a file request's under Details.
function showInternalError() {
  const errors = [frameError, fileError].filter((e) => e !== null);
  $('internal-error-detail').textContent = errors.join('\n\n');
  $('internal-error').hidden = errors.length === 0;
}

// FR-30: every download is disabled while the input is invalid or the engine is not ready.
// Load needs only the engine.
function updateButtons() {
  const ready = engine.state === 'ready';
  for (const {button} of Object.values(FILES)) $(button).disabled = !(valid && ready);
  $('load-json').disabled = !ready;
}

// --- Files (FR-30) -----------------------------------------------------------------------------

// A load or download that gave no file says why: the bridge's problems under a heading, in
// #file-problems, as the frame's own problems show; or an internal error (FR-32). Neither
// touches the frame's state: what is valid, the graying, the buttons and the frame's own
// problems stay as they were. The next file request, or a change to the form, clears both.
function fileProblems(heading, problems) {
  $('file-problems').textContent = [heading, ...problems.map((p) => `- ${p}`)].join('\n');
  $('file-problems').hidden = false;
}

function fileFailed(detail) {
  fileError = detail;
  showInternalError();
}

function clearFileMessages() {
  $('file-problems').textContent = '';
  $('file-problems').hidden = true;
  fileError = null;
  showInternalError();
}

function malformed(op, reply) {
  const text = JSON.stringify(
    reply, (key, value) => (key === 'bytes' ? `<${value.length} bytes>` : value));
  return new Error(`The engine's ${op} reply is malformed: ${text}`);
}

// A pdf, stl, save or load reply: {ok: true, ...} is the op's result, and true is returned.
// {ok: false, problems} (the input is refused) shows the problems under `heading`;
// {ok: false, error} (a traceback) shows as the file's internal error. Anything else throws.
// A superseded stl reply is not an error, and never comes here: stl.make answers it with the
// newer request's reply.
function answered(op, reply, heading) {
  if (reply.ok) return true;
  if (Array.isArray(reply.problems) && reply.problems.length) {
    fileProblems(heading, reply.problems);
  } else if (typeof reply.error === 'string') {
    fileFailed(reply.error);
  } else {
    throw malformed(op, reply);
  }
  return false;
}

// The browser's local date as YYYY-MM-DD, for the PDF's title block.
function today() {
  const date = new Date();
  const two = (n) => String(n).padStart(2, '0');
  return `${date.getFullYear()}-${two(date.getMonth() + 1)}-${two(date.getDate())}`;
}

// Save bytes as a file, through a Blob URL. It is typed as plain bytes so that every browser
// saves the file rather than opening it.
function saveFile(name, bytes) {
  const url = URL.createObjectURL(new Blob([bytes], {type: 'application/octet-stream'}));
  const link = element('a', {href: url, download: name});
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), REVOKE_MS);
}

// Make a file and download it. The values are the form's at the click, and the bridge's
// answer decides, not the button's state, which can be a moment behind what was typed:
// refused values show their problems and nothing downloads. The STL comes from the cache
// when it was made for these values.
async function download(op) {
  const button = $(FILES[op].button);
  if (button.getAttribute('aria-busy') === 'true') return;  // one file at a time per button
  clearFileMessages();
  button.setAttribute('aria-busy', 'true');
  try {
    const values = form.values();
    let reply;
    if (op === 'stl') {
      const updateId = currentUpdate();
      reply = stl.cached(updateId) ?? await stl.make(values, updateId);
    } else {
      reply = await engine.request(op, op === 'pdf' ? {values, today: today()} : {values});
    }
    if (!answered(op, reply, `Could not make ${FILES[op].what}:`)) return;
    if (typeof reply.file !== 'string' || !(reply.bytes instanceof Uint8Array)) {
      throw malformed(op, reply);
    }
    saveFile(reply.file, reply.bytes);
  } catch (error) {
    // A stopped engine shows its own failure.
    if (!(error instanceof EngineStopped)) fileFailed(describe(error));
  } finally {
    button.setAttribute('aria-busy', 'false');
  }
}

// Load a design file. The bridge reads it with the command line's checks (FR-15b, FR-16).
// On success every input takes the file's values; otherwise its problems show under "Could
// not load <file name>:" and the form is unchanged.
async function loadFile(file) {
  clearFileMessages();
  try {
    const reply = await engine.request('load', {text: await file.text()});
    if (!answered('load', reply, `Could not load ${file.name}:`)) return;
    if (!fits(form.params, reply.values)) throw malformed('load', reply);
    form.set(reply.values);
    $('note-unreadable').hidden = true;  // the form holds the file's values now
    formChanged();
    sendUpdate();
  } catch (error) {
    if (!(error instanceof EngineStopped)) fileFailed(describe(error));
  }
}

// --- Guide and footer (FR-33) ------------------------------------------------------------------

// The "?" guide is guide.html's <article id="guide-text">, shown in the #guide panel
// (style.css places it):
//   - wider than NARROW: a column at the right, beside the inputs and the drawing;
//   - NARROW but wider than PHONE: over the right of the drawing pane;
//   - PHONE: over the whole screen, as a modal dialog (role="dialog", aria-modal="true") that
//     keeps the keyboard focus inside it: Tab and Shift+Tab wrap around.
// Opening it focuses the panel. It closes with its × button, with "? Guide" (which toggles it),
// or with Escape: on a phone wherever the focus is, elsewhere only with the focus inside the
// guide (an Escape in the form, or one the open menu takes, leaves it open). Closing it by ×
// or Escape returns focus to "? Guide".
// A step's "Show me" shows what its data-target (a CSS selector) names, and does nothing more:
// it opens each match that is a group (<details>), highlights every match for HIGHLIGHT_MS,
// scrolls the first into view and focuses it (a group by its summary). One step is
// highlighted at a time: a "Show me" clears the last one's highlight first, even when its own
// target is an invalid selector or not on the page, which shows "Internal error". Where the
// guide covers part of the page (NARROW, PHONE), "Show me" closes it first.
const HIGHLIGHT_MS = 3000;
const NARROW = '(width <= 1000px)';  // the same widths as style.css's
const PHONE = '(width <= 700px)';
const FOCUSABLE = 'a[href], button:not(:disabled), input:not(:disabled), select:not(:disabled), '
  + 'textarea:not(:disabled), [tabindex]:not([tabindex="-1"])';
const SHORT_SHA = 12;                // hex digits of the engine's sha256 the footer shows
let highlighted = [];
let highlightTimer = null;

async function loadGuide() {
  try {
    const response = await fetch('guide.html', {cache: 'no-cache'});
    if (!response.ok) throw new Error(`${response.status} ${response.statusText}: guide.html`);
    const parsed = new DOMParser().parseFromString(await response.text(), 'text/html');
    const text = parsed.getElementById('guide-text');
    if (!text) throw new Error('guide.html has no <article id="guide-text">.');
    $('guide-body').replaceChildren(document.importNode(text, true));
  } catch (error) {
    $('guide-body').replaceChildren(element('p', {
      className: 'load-failed', textContent: `The guide could not load: ${describe(error)}`}));
  }
}

const guideOpen = () => !$('guide').hidden;

function showGuide(open) {
  $('guide').hidden = !open;
  $('open-guide').setAttribute('aria-expanded', String(open));
}

function openGuide() {
  showGuide(true);
  $('guide').focus();
}

function closeGuide() {
  showGuide(false);
  $('open-guide').focus();
}

// On a phone the guide is a modal dialog; elsewhere a panel beside or over the page.
function markGuideModal() {
  const guide = $('guide');
  if (matchMedia(PHONE).matches) {
    guide.setAttribute('role', 'dialog');
    guide.setAttribute('aria-modal', 'true');
  } else {
    guide.removeAttribute('role');
    guide.removeAttribute('aria-modal');
  }
}

// While the guide is a modal dialog, Tab from its last control goes to its first, and
// Shift+Tab from its first control (or from the panel itself) to its last.
function keepFocusInGuide(event) {
  if (event.key !== 'Tab' || !matchMedia(PHONE).matches) return;
  const inside = [...$('guide').querySelectorAll(FOCUSABLE)];
  const [first, last] = [inside[0], inside.at(-1)];
  const at = document.activeElement;
  if (event.shiftKey && (at === first || at === $('guide'))) {
    last.focus();
    event.preventDefault();
  } else if (!event.shiftKey && at === last) {
    first.focus();
    event.preventDefault();
  }
}

function unhighlight() {
  clearTimeout(highlightTimer);
  for (const target of highlighted) target.classList.remove('highlight');
  highlighted = [];
}

function showMe(selector) {
  unhighlight();
  const targets = [...document.querySelectorAll(selector)];  // throws on an invalid selector
  if (!targets.length) throw new Error(`The guide's "Show me" finds nothing for ${selector}.`);
  if (matchMedia(NARROW).matches) showGuide(false);
  for (const target of targets) {
    if (target instanceof HTMLDetailsElement) target.open = true;
    target.classList.add('highlight');
  }
  highlighted = targets;
  highlightTimer = setTimeout(unhighlight, HIGHLIGHT_MS);
  const [first] = targets;
  first.scrollIntoView({block: 'nearest'});
  const focus = first instanceof HTMLDetailsElement ? first.querySelector('summary') : first;
  focus.focus({preventScroll: true});
}

// The footer: the Sketch-A-Bike CAD version, and the date and short sha256 of the engine's files (the
// wasm's sha256; its title gives it in full), from version.json, which tools/build_web.py
// writes. The running engine's own version joins them once it is ready (Engine.receive). The
// "PythonSCAD source" link goes to the engine's release tag in its repository (FR-34); until
// then, or if version.json cannot load, it goes to the repository itself.
async function loadVersions() {
  try {
    const response = await fetch('version.json', {cache: 'no-cache'});
    if (!response.ok) throw new Error(`${response.status} ${response.statusText}: version.json`);
    const {sabcad, engine} = await response.json();
    const wasm = engine?.sha256?.['pythonscad.wasm'];
    const lacking = Object.entries({
      sabcad, 'engine.last_modified': engine?.last_modified,
      'engine.sha256 of pythonscad.wasm': wasm, 'engine.release': engine?.release,
      'engine.source': engine?.source,
    }).filter(([, value]) => typeof value !== 'string').map(([key]) => key);
    if (lacking.length) throw new Error(`version.json lacks ${lacking.join(', ')}.`);
    $('version-sabcad').textContent = `Sketch-A-Bike CAD ${sabcad}`;
    Object.assign($('version-engine'), {
      textContent: `engine files of ${engine.last_modified}, sha256 ${wasm.slice(0, SHORT_SHA)}`,
      title: `pythonscad.wasm sha256 ${wasm}`,
    });
    $('engine-source').href = `${engine.source}/tree/${encodeURIComponent(engine.release)}`;
  } catch (error) {
    $('version-sabcad').classList.add('load-failed');
    $('version-sabcad').textContent = `The versions could not load: ${describe(error)}`;
  }
}

// --- Changes to the form -----------------------------------------------------------------------

// After every change, typed, loaded or reset: the values are kept (FR-31), and a message
// about an earlier file no longer applies.
function formChanged() {
  clearFileMessages();
  autosave.save(form.values());
}

function resetToDefaults() {
  menu.open = false;
  if (!form) return;
  form.set(form.defaults());
  $('note-unreadable').hidden = true;  // the form holds the defaults on purpose now
  formChanged();
  sendUpdate();
}

function selectTab(tab) {
  for (const t of tabs) {
    const selected = t === tab;
    t.setAttribute('aria-selected', String(selected));
    t.tabIndex = selected ? 0 : -1;
    $(t.getAttribute('aria-controls')).hidden = !selected;
  }
  $('view-hint').textContent = HINTS[tab.dataset.view];
  shownView = tab.dataset.view;
  showCutNote();
  if (model.open) model.opened();
  else model.closed();
}

function tabKey(event) {
  const step = {ArrowLeft: -1, ArrowRight: 1}[event.key];
  if (!step) return;
  const next = tabs[(tabs.indexOf(event.target) + step + tabs.length) % tabs.length];
  selectTab(next);
  next.focus();
}

// Build the form, then put the autosaved values back (FR-31). This happens before anything
// can be typed, so it never replaces typing. The values are saved at once, which also shows
// the autosave note at load when storage fails.
async function loadForm() {
  try {
    const response = await fetch('params.json', {cache: 'no-cache'});
    if (!response.ok) throw new Error(`${response.status} ${response.statusText}: params.json`);
    form = new Form($('inputs'), await response.json());
  } catch (error) {
    $('inputs').replaceChildren(element('p', {
      className: 'form-failed', textContent: `The form could not load: ${describe(error)}`}));
    return;
  }
  const restored = autosave.restore(form.params, form.fills);
  if (restored) form.set(restored);
  autosave.save(form.values());
  sendUpdate();
}

engine.onError = internalError;
// FR-32: an error that no handler caught shows on the page, as a file request's does (the
// frame's state stays as it was). Taking the event from the browser (preventDefault) keeps
// it from reporting the error itself, so the page logs it to the console, with its stack, for
// developers and for the browser tests, which fail on any console error they did not expect.
// A request that failed because the engine stopped is not one: the engine shows its own
// failure, with Retry.
function uncaught(cause) {
  if (cause instanceof EngineStopped) return;
  console.error(`Uncaught, shown as "Internal error": ${describe(cause)}`,
                cause instanceof Error ? cause.stack : '');
  fileFailed(describe(cause));
}
window.addEventListener('error', (event) => {
  event.preventDefault();
  uncaught(event.error ?? event.message);
});
window.addEventListener('unhandledrejection', (event) => {
  event.preventDefault();
  uncaught(event.reason);
});
engine.onState = (state) => {
  updateButtons();
  if (state === 'ready') sendUpdate();  // also after Retry: a failed worker's requests are lost
};
$('engine-retry').addEventListener('click', () => engine.start());
$('inputs').addEventListener('input', () => {
  formChanged();
  scheduleUpdate();
});
for (const [op, {button}] of Object.entries(FILES)) {
  $(button).addEventListener('click', () => download(op));
}
$('load-json').addEventListener('click', () => $('load-file').click());
$('load-file').addEventListener('change', (event) => {
  const [file] = event.target.files;
  event.target.value = '';  // so that choosing the same file again loads it again
  if (file) loadFile(file);
});
$('reset-defaults').addEventListener('click', resetToDefaults);
// The menu closes on a click elsewhere, or on Escape.
document.addEventListener('click', (event) => {
  if (!menu.contains(event.target)) menu.open = false;
});
menu.addEventListener('keydown', (event) => {
  if (event.key !== 'Escape' || !menu.open) return;
  event.preventDefault();  // this Escape is taken: it does not also close the guide
  menu.open = false;
  menu.querySelector('summary').focus();
});
$('reset-view').addEventListener('click', () => {
  const tab = tabs.find((t) => t.getAttribute('aria-selected') === 'true');
  (views[tab.dataset.view] ?? model).fit();
});
for (const tab of tabs) {
  tab.addEventListener('click', () => selectTab(tab));
  tab.addEventListener('keydown', tabKey);
}
$('beta-close').addEventListener('click', () => {
  $('beta-banner').hidden = true;
  document.querySelector('.topbar button:not(:disabled)').focus();
});
$('open-guide').addEventListener('click', () => (guideOpen() ? closeGuide() : openGuide()));
$('close-guide').addEventListener('click', closeGuide);
document.addEventListener('keydown', (event) => {
  if (event.key !== 'Escape' || event.defaultPrevented || !guideOpen()) return;
  if (matchMedia(PHONE).matches || $('guide').contains(event.target)) closeGuide();
});
markGuideModal();
matchMedia(PHONE).addEventListener('change', markGuideModal);
$('guide').addEventListener('keydown', keepFocusInGuide);
$('guide').addEventListener('click', (event) => {
  const button = event.target.closest('[data-target]');
  if (!button) return;
  try {
    showMe(button.dataset.target);
  } catch (error) {
    fileFailed(describe(error));
  }
});
engine.start();
loadForm();
loadGuide();
loadVersions();
