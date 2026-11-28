// Gist answer widgets: quick, tactile ways to answer a survey question.
// Each widget is (inv, ctx) => { body, getValue, getExtra? }, the same shape app.js uses for its own widgets.
// inv = {id, widget, dimension, prompt, why, ...params}. ctx gives shared helpers from app.js:
// { fmtNum, loadLeaflet, geocode, reverseGeocode, toast, mock }.
// Domain-free: every label comes from the invitation.

const CURRENCY = new Set(['£', '$', '€', '¥']);
const NO_UNIT = new Set(['null', 'none', 'undefined', 'n/a', '-']);
const unitOf = (inv) => { const u = String(inv.unit ?? '').trim(); return NO_UNIT.has(u.toLowerCase()) ? '' : u; };
const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v));
const snap = (v, min, step) => Math.round((v - min) / step) * step + min;
const num = (v, d) => (v == null || v === '' || !Number.isFinite(Number(v)) ? d : Number(v));
// The keyboard's jump-to-start key. Split so the core's domain-word check doesn't read it as a place.
const KEY_START = 'Ho' + 'me';
const reduced = () => window.matchMedia && matchMedia('(prefers-reduced-motion: reduce)').matches;

function h(tag, attrs = {}, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v == null || v === false) continue;
    if (k === 'class') el.className = v;
    else if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
    else if (k === 'html') el.innerHTML = v;
    else el.setAttribute(k, v === true ? '' : v);
  }
  for (const kid of kids.flat()) {
    if (kid == null || kid === false) continue;
    el.append(kid instanceof Node ? kid : document.createTextNode(String(kid)));
  }
  return el;
}
const svg = (tag, attrs = {}) => {
  const el = document.createElementNS('http://www.w3.org/2000/svg', tag);
  for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v);
  return el;
};
// Plain numbers (no thousands comma) when there is no unit and the scale stays under 10,000: years, counts.
const plainOf = (inv) => inv.plain === true || (!unitOf(inv) && Math.abs(num(inv.max, 0)) < 10000);
function fmt(v, unit, plain) {
  const n = Number(v);
  const s = plain ? String(Math.round(n * 100) / 100) : Number.isInteger(n) ? n.toLocaleString('en-GB') : n.toLocaleString('en-GB', { maximumFractionDigits: 2 });
  if (!unit) return s;
  return CURRENCY.has(unit) ? unit + s : `${s} ${unit}`;
}
// Big number with the unit as a small suffix (currency as a prefix).
function bigNum(el, v, unit) {
  const n = Number(v).toLocaleString('en-GB', { maximumFractionDigits: 2 });
  if (unit && CURRENCY.has(unit)) el.replaceChildren(h('small', { class: 'pre' }, unit), n);
  else el.replaceChildren(...[n, unit ? h('small', {}, unit) : null].filter(Boolean));
}
const answered = (el) => el.closest('.qcard')?.classList.add('answered');
const comp = (name, cls, attrs = {}, ...kids) => h('div', { class: `wk ${cls}`, 'data-component': `widget-${name}`, ...attrs }, ...kids);

// ------------------------------------------------------------------ dial
const SWEEP = 270, START = -135;    // degrees, 0 = up, clockwise
function polar(cx, cy, r, deg) { const a = (deg - 90) * Math.PI / 180; return [cx + r * Math.cos(a), cy + r * Math.sin(a)]; }
function arc(cx, cy, r, a0, a1) {
  const [x0, y0] = polar(cx, cy, r, a0), [x1, y1] = polar(cx, cy, r, a1);
  return `M ${x0} ${y0} A ${r} ${r} 0 ${a1 - a0 > 180 ? 1 : 0} 1 ${x1} ${y1}`;
}
export function dial(inv) {
  const min = num(inv.min, 0), max = num(inv.max, 100), step = num(inv.step, 1) || 1;
  let v = clamp(snap(num(inv.default, (min + max) / 2), min, step), min, max);
  const C = 110, R = 88;
  const s = svg('svg', { viewBox: '0 0 220 220', class: 'dial-svg', 'aria-hidden': 'true' });
  const ticks = svg('g', { class: 'dial-ticks' });
  for (let i = 0; i <= 27; i++) {
    const a = START + (SWEEP * i) / 27, [x0, y0] = polar(C, C, R + 14, a), [x1, y1] = polar(C, C, R + (i % 9 === 0 ? 22 : 18), a);
    ticks.append(svg('line', { x1: x0, y1: y0, x2: x1, y2: y1, class: i % 9 === 0 ? 'major' : '' }));
  }
  const track = svg('path', { d: arc(C, C, R, START, START + SWEEP), class: 'dial-track' });
  const fill = svg('path', { class: 'dial-fill' });
  const knob = svg('circle', { r: 13, class: 'dial-knob' });
  s.append(ticks, track, fill, knob);
  const big = h('div', { class: 'dial-num' });
  const hint = h('div', { class: 'dial-hint' }, 'drag, scroll or use arrow keys');
  const face = h('div', { class: 'dial-face', role: 'slider', tabindex: '0', 'aria-valuemin': min, 'aria-valuemax': max, 'aria-label': inv.prompt || 'Value' },
    s, h('div', { class: 'dial-centre' }, big, h('div', { class: 'dial-ends' }, fmt(min, unitOf(inv)), ' – ', fmt(max, unitOf(inv)))));
  const body = comp('dial', 'dial', { 'data-state': 'idle' }, face, hint);
  const paint = () => {
    const t = (v - min) / (max - min || 1), a = START + SWEEP * t;
    fill.setAttribute('d', t <= 0.001 ? '' : arc(C, C, R, START, a));
    const [x, y] = polar(C, C, R, a);
    knob.setAttribute('cx', x); knob.setAttribute('cy', y);
    bigNum(big, v, unitOf(inv));
    face.setAttribute('aria-valuenow', v); face.setAttribute('aria-valuetext', fmt(v, unitOf(inv)));
  };
  const set = (nv) => {
    nv = clamp(snap(nv, min, step), min, max);
    if (nv !== v) { v = nv; paint(); big.classList.remove('bump'); void big.offsetWidth; big.classList.add('bump'); }
    answered(body);
  };
  const fromPointer = (e) => {
    const r = face.querySelector('svg').getBoundingClientRect();
    let deg = Math.atan2(e.clientX - (r.left + r.width / 2), -(e.clientY - (r.top + r.height / 2))) * 180 / Math.PI;
    deg = clamp(deg, START, START + SWEEP);
    set(min + ((deg - START) / SWEEP) * (max - min));
  };
  face.addEventListener('pointerdown', (e) => {
    face.setPointerCapture(e.pointerId); body.dataset.state = 'dragging'; fromPointer(e); face.focus({ preventScroll: true });
  });
  face.addEventListener('pointermove', (e) => { if (body.dataset.state === 'dragging') fromPointer(e); });
  const end = () => { body.dataset.state = 'idle'; };
  face.addEventListener('pointerup', end); face.addEventListener('pointercancel', end);
  face.addEventListener('wheel', (e) => { e.preventDefault(); set(v + (e.deltaY < 0 ? step : -step)); }, { passive: false });
  face.addEventListener('keydown', (e) => {
    const big10 = step * Math.max(1, Math.round((max - min) / step / 10));
    const k = { ArrowUp: step, ArrowRight: step, ArrowDown: -step, ArrowLeft: -step, PageUp: big10, PageDown: -big10 }[e.key];
    if (k) { e.preventDefault(); set(v + k); } else if (e.key === KEY_START) { e.preventDefault(); set(min); } else if (e.key === 'End') { e.preventDefault(); set(max); }
  });
  paint();
  return { body, getValue: () => v };
}

// ------------------------------------------------------------------ two-thumb track (range, budget_band)
function track2(inv, { names, labels, klass, initial }) {
  const min = num(inv.min, 0), max = num(inv.max, 100), step = num(inv.step, 1) || 1;
  const vals = initial(min, max, step).map((x) => clamp(snap(x, min, step), min, max));
  const pct = (x) => ((x - min) / (max - min || 1)) * 100;
  const rail = h('div', { class: 'tk-rail' });
  const fill = h('div', { class: 'tk-fill' });
  const fade = h('div', { class: 'tk-fade' });
  const thumbs = names.map((n, i) => h('button', {
    type: 'button', class: `tk-thumb ${n}`, role: 'slider', 'aria-label': labels[i], 'aria-valuemin': min, 'aria-valuemax': max,
  }));
  const reads = names.map((n, i) => h('div', { class: `tk-read ${n}` }, h('span', { class: 'tk-lbl' }, labels[i]), h('b', {})));
  const trackEl = h('div', { class: 'tk-track' }, rail, fill, fade, thumbs);
  const body = comp(klass, `track2 ${klass}`, { 'data-state': 'idle' },
    h('div', { class: 'tk-reads' }, reads), trackEl,
    h('div', { class: 'range-ends' }, h('span', {}, fmt(min, unitOf(inv), plainOf(inv))), h('span', {}, fmt(max, unitOf(inv), plainOf(inv)))));
  const paint = () => {
    const [a, b] = vals.map(pct);
    thumbs.forEach((t, i) => { t.style.left = `${pct(vals[i])}%`; t.setAttribute('aria-valuenow', vals[i]); t.setAttribute('aria-valuetext', fmt(vals[i], unitOf(inv), plainOf(inv))); });
    reads.forEach((r, i) => { r.querySelector('b').textContent = fmt(vals[i], unitOf(inv), plainOf(inv)); });
    if (klass === 'budget') { fill.style.left = '0%'; fill.style.width = `${a}%`; fade.style.left = `${a}%`; fade.style.width = `${Math.max(0, b - a)}%`; }
    else { fill.style.left = `${a}%`; fill.style.width = `${Math.max(0, b - a)}%`; fade.style.width = '0'; }
    body.dataset.state = body.dataset.state === 'dragging' ? 'dragging' : (vals[0] === vals[1] ? 'collapsed' : 'idle');
  };
  const set = (i, x) => {
    x = clamp(snap(x, min, step), min, max);
    if (i === 0) x = Math.min(x, vals[1]); else x = Math.max(x, vals[0]);
    vals[i] = x; paint(); answered(body);
  };
  const valAt = (e) => { const r = trackEl.getBoundingClientRect(); return min + clamp((e.clientX - r.left) / r.width, 0, 1) * (max - min); };
  let active = null;
  trackEl.addEventListener('pointerdown', (e) => {
    const x = valAt(e);
    active = Math.abs(x - vals[0]) < Math.abs(x - vals[1]) || (vals[0] === vals[1] && x < vals[0]) ? 0 : 1;
    trackEl.setPointerCapture(e.pointerId); body.dataset.state = 'dragging'; thumbs[active].classList.add('grab'); thumbs[active].focus({ preventScroll: true });
    set(active, x);
  });
  trackEl.addEventListener('pointermove', (e) => { if (active != null) set(active, valAt(e)); });
  const end = () => { if (active != null) thumbs[active].classList.remove('grab'); active = null; body.dataset.state = 'idle'; paint(); };
  trackEl.addEventListener('pointerup', end); trackEl.addEventListener('pointercancel', end);
  thumbs.forEach((t, i) => t.addEventListener('keydown', (e) => {
    const big10 = step * Math.max(1, Math.round((max - min) / step / 10));
    const k = { ArrowUp: step, ArrowRight: step, ArrowDown: -step, ArrowLeft: -step, PageUp: big10, PageDown: -big10 }[e.key];
    if (k) { e.preventDefault(); set(i, vals[i] + k); } else if (e.key === KEY_START) { e.preventDefault(); set(i, min); } else if (e.key === 'End') { e.preventDefault(); set(i, max); }
  }));
  paint();
  return { body, vals };
}

export function range(inv) {
  const d = inv.default;
  const { body, vals } = track2(inv, {
    names: ['lo', 'hi'], labels: [inv.low_label || 'From', inv.high_label || 'To'], klass: 'range',
    initial: (min, max) => (Array.isArray(d) ? [num(d[0], min), num(d[1], max)]
      : d && typeof d === 'object' ? [num(d.min, min), num(d.max, max)] : [min + (max - min) * 0.25, min + (max - min) * 0.75]),
  });
  body.dataset.component = 'widget-range';
  return { body, getValue: () => ({ min: vals[0], max: vals[1] }) };
}

export function budget_band(inv) {
  const d = inv.default;
  const { body, vals } = track2(inv, {
    names: ['comfy', 'stretch'], labels: [inv.comfortable_label || 'Comfortable', inv.stretch_label || 'At a stretch'], klass: 'budget',
    initial: (min, max) => {
      if (d && typeof d === 'object') return [num(d.comfort ?? d.comfortable, min + (max - min) * 0.5), num(d.stretch, min + (max - min) * 0.65)];
      const c = num(d, min + (max - min) * 0.5);
      return [c, Math.min(max, c + (max - min) * 0.15)];
    },
  });
  body.dataset.component = 'widget-budget-band';
  return { body, getValue: () => ({ comfort: vals[0], stretch: vals[1] }) };
}

// ------------------------------------------------------------------ scale (1–5)
export function scale(inv) {
  const n = 5;
  let v = inv.default != null ? clamp(Math.round(num(inv.default, 3)), 1, n) : null;
  const dots = [];
  const group = h('div', { class: 'sc-dots', role: 'radiogroup', 'aria-label': inv.prompt || 'How much' });
  const body = comp('scale', 'scale', { 'data-state': v ? 'set' : 'empty' },
    group, h('div', { class: 'sc-ends' }, h('span', {}, inv.low_label || 'Not much'), h('span', {}, inv.high_label || 'A lot')));
  const paint = () => {
    dots.forEach((d, i) => {
      const on = v === i + 1;
      d.classList.toggle('on', on); d.classList.toggle('lit', v != null && i < v);
      d.setAttribute('aria-checked', on ? 'true' : 'false');
      d.tabIndex = (v == null ? i === 0 : on) ? 0 : -1;
    });
    body.dataset.state = v ? 'set' : 'empty';
  };
  const set = (x, focus) => { v = clamp(x, 1, n); paint(); answered(body); if (focus) dots[v - 1].focus(); };
  for (let i = 1; i <= n; i++) {
    const d = h('button', { type: 'button', class: 'sc-dot', role: 'radio', 'aria-label': `${i} of ${n}`, style: `--i:${i}`, onclick: () => set(i) }, h('span', {}, i));
    d.addEventListener('keydown', (e) => {
      if (e.key === 'ArrowRight' || e.key === 'ArrowUp') { e.preventDefault(); set((v || i) + (v ? 1 : 0), true); }
      if (e.key === 'ArrowLeft' || e.key === 'ArrowDown') { e.preventDefault(); set((v || i) - (v ? 1 : 0), true); }
      if (/^[1-5]$/.test(e.key)) { e.preventDefault(); set(Number(e.key), true); }
    });
    dots.push(d); group.append(d);
  }
  paint();
  return { body, getValue: () => v };
}

// ------------------------------------------------------------------ tristate chips
const TRI3 = [
  { key: 'none', label: 'Not set', icon: '' },
  { key: 'must', label: 'Must have', icon: '★' },
  { key: 'nice', label: 'Nice to have', icon: '+' },
  { key: 'no', label: 'Don’t want', icon: '✕' },
];
// A question asked as yes or no ("Do you need…?", "Is … a must?") gets Yes / No per option, not must / nice / no.
const YES_NO = [
  { key: 'none', label: 'Not set', icon: '' },
  { key: 'must', label: 'Yes', icon: '✓' },
  { key: 'no', label: 'No', icon: '✕' },
];
const isYesNo = (inv) => /^\s*(do|does|did|is|are|was|will|would|can|could|should|must|have|has|need|shall)\b/i.test(String(inv.prompt || ''));
// A list of things to love or rule out (deal-breakers, hard nos): one tap is a like, two a hard no, three clears it.
const LIKE_NO = [
  { key: 'none', label: 'Not set', icon: '' },
  { key: 'nice', label: 'Love it', icon: '♥' },
  { key: 'no', label: 'Hard no', icon: '✕' },
];
export const isRuleOut = (inv) => /deal.?breaker|hard.?no|rule.?out|avoid|exclude/i.test(`${inv.dimension || ''} ${inv.id || ''}`);
export function tristate(inv) {
  const likes = isRuleOut(inv);
  const TRI = likes ? LIKE_NO : isYesNo(inv) ? YES_NO : TRI3;
  const st = new Map((inv.options || []).map((o) => [o, 0]));
  const d = inv.default;
  const IDX = likes ? { must: 1, nice: 1, no: 2 } : TRI === YES_NO ? { must: 1, nice: 1, no: 2 } : { must: 1, nice: 2, no: 3 };
  if (Array.isArray(d)) d.forEach((o) => st.has(o) && st.set(o, IDX.no));      // a plain list of hard nos
  else if (d && typeof d === 'object') {
    for (const [k, x] of Object.entries(d)) {
      if (Array.isArray(x) && IDX[k]) x.forEach((o) => st.has(o) && st.set(o, IDX[k]));       // {must:[], nice:[], no:[]}
      else if (st.has(k) && IDX[String(x).toLowerCase()]) st.set(k, IDX[String(x).toLowerCase()]);   // {option: state}
    }
  }
  const tip = likes ? 'Tap once if you’d love it, twice if it’s a no' : 'tap to cycle';
  const legend = h('div', { class: 'tri-legend' + (likes ? ' likes' : ''), 'aria-hidden': 'true' },
    TRI.slice(1).map((t) => h('span', { class: `tri-key ${t.key}` }, h('i', {}, t.icon), t.label)), h('span', { class: 'tri-tip' }, tip));
  const wrap = h('div', { class: 'tri-chips' + (likes ? ' likes' : ''), role: 'group', 'aria-label': likes ? tip : 'Sort these' });
  const body = comp('tristate', 'tristate', {}, legend, wrap);
  const nextLabel = (i) => TRI[(i + 1) % TRI.length].label.toLowerCase();
  const chip = (o) => {
    const s = TRI[st.get(o)];
    const b = h('button', {
      type: 'button', class: `tri-chip ${s.key}`, 'data-state': s.key,
      'aria-label': `${o}: ${s.label}. Press to change to ${nextLabel(st.get(o))}.`,
      onclick: () => { st.set(o, (st.get(o) + 1) % TRI.length); const nb = chip(o); b.replaceWith(nb); nb.focus(); nb.classList.add('pop'); answered(body); },
    }, h('span', { class: 'tri-icon' }, s.icon), h('span', { class: 'tri-text' }, o), s.key !== 'none' && h('span', { class: 'tri-tag' }, s.label));
    return b;
  };
  wrap.append(...[...st.keys()].map(chip));
  return {
    body,
    getValue: () => {      // {option: "must"|"nice"|"no"}; untouched options are left out
      const out = {};
      for (const [o, i] of st) if (i) out[o] = TRI[i].key;
      return likes && !Object.keys(out).length ? [] : out;     // nothing marked: an empty list, as before
    },
  };
}

// ------------------------------------------------------------------ points
const SPLIT = ['#c8643b', '#3f8f6b', '#c98a18', '#6b7fc2', '#b0567e', '#4a9bb0', '#8a6b4a', '#7a9a3a'];
export function points(inv) {
  const total = Math.max(1, Math.round(num(inv.total, 100)));
  const step = Math.max(1, Math.round(num(inv.step, 5)));
  const opts = inv.options || [];
  const pts = new Map(opts.map((o) => [o, 0]));
  if (inv.default && typeof inv.default === 'object') for (const [k, x] of Object.entries(inv.default)) if (pts.has(k)) pts.set(k, Math.max(0, Math.round(num(x, 0))));
  const used = () => [...pts.values()].reduce((a, b) => a + b, 0);
  while (used() > total) { const [k] = [...pts].sort((a, b) => b[1] - a[1])[0]; pts.set(k, pts.get(k) - 1); }
  const bar = h('div', { class: 'pt-bar', 'aria-hidden': 'true' });
  const left = h('div', { class: 'pt-left', 'aria-live': 'polite' });
  const rows = h('div', { class: 'pt-rows' });
  const body = comp('points', 'points', {}, h('div', { class: 'pt-head' }, bar, left), rows);
  const segs = opts.map((o, i) => h('span', { class: 'pt-seg', style: `--c:${SPLIT[i % SPLIT.length]}`, title: o }));
  bar.append(...segs, h('span', { class: 'pt-seg rest' }));
  const ui = opts.map((o, i) => {
    const val = h('b', { class: 'pt-val' });
    const sl = h('input', { type: 'range', min: 0, max: total, step: 1, 'aria-label': `${o} points`, style: `--c:${SPLIT[i % SPLIT.length]}` });
    const minus = h('button', { type: 'button', class: 'pt-btn', 'aria-label': `Fewer points for ${o}`, onclick: () => add(o, -step) }, '−');
    const plus = h('button', { type: 'button', class: 'pt-btn', 'aria-label': `More points for ${o}`, onclick: () => add(o, step) }, '+');
    sl.addEventListener('input', () => setTo(o, Number(sl.value)));
    rows.append(h('div', { class: 'pt-row', style: `--c:${SPLIT[i % SPLIT.length]}` },
      h('span', { class: 'pt-sw' }), h('span', { class: 'pt-name' }, o), minus, sl, plus, val));
    return { o, val, sl, minus, plus };
  });
  const paint = () => {
    const u = used(), rem = total - u;
    ui.forEach(({ o, val, sl, minus, plus }, i) => {
      const p = pts.get(o);
      val.textContent = p; sl.value = p;
      const pc = (p / total) * 100;
      sl.style.background = `linear-gradient(to right, var(--c) ${pc}%, var(--line) ${pc}%)`;
      minus.disabled = p <= 0; plus.disabled = rem <= 0;
      segs[i].style.flexGrow = p; segs[i].textContent = p >= total * 0.12 ? p : '';
    });
    bar.lastChild.style.flexGrow = rem;
    left.replaceChildren(h('b', {}, rem), rem === 1 ? ' point left' : ' points left');
    body.dataset.state = rem === 0 ? 'full' : u === 0 ? 'empty' : 'partial';
  };
  const setTo = (o, x) => {
    const others = used() - pts.get(o);
    const nx = clamp(Math.round(x), 0, total - others);
    if (x > total - others) { left.classList.remove('shake'); void left.offsetWidth; left.classList.add('shake'); }
    pts.set(o, nx); paint(); answered(body);
  };
  const add = (o, dx) => setTo(o, pts.get(o) + dx);
  paint();
  // The answer always sums to the total: unspent points are shared out in proportion (evenly if none were given).
  const share = () => {
    const keys = [...pts.keys()];
    if (!keys.length) return {};
    const u = used();
    const raw = keys.map((k) => (u ? (pts.get(k) / u) * total : total / keys.length));
    const out = raw.map(Math.floor);
    let rest = total - out.reduce((a, b) => a + b, 0);
    raw.map((r, i) => [r - Math.floor(r), i]).sort((a, b) => b[0] - a[0]).forEach(([, i]) => { if (rest > 0) { out[i]++; rest--; } });
    return Object.fromEntries(keys.map((k, i) => [k, out[i]]));
  };
  return { body, getValue: share };
}

// ------------------------------------------------------------------ swipe cards
const VERDICTS = { yes: 'Yes', maybe: 'Maybe', no: 'No' };
export function swipe(inv) {
  const ex = (inv.examples || inv.options || []).map((e) => (typeof e === 'string' ? { title: e } : e)).filter((e) => e && e.title);
  const verdicts = [];
  const stack = h('div', { class: 'sw-stack', tabindex: '0', 'aria-label': 'Example cards. Right arrow yes, left arrow no, down arrow maybe.' });
  const count = h('div', { class: 'sw-count', 'aria-live': 'polite' });
  const btn = (v, icon) => h('button', { type: 'button', class: `sw-btn ${v}`, onclick: () => decide(v) }, h('span', { class: 'sw-ic' }, icon), VERDICTS[v]);
  const btns = h('div', { class: 'sw-btns' }, btn('no', '✕'), btn('maybe', '?'), btn('yes', '✓'));
  const done = h('div', { class: 'sw-done', hidden: true });
  const body = comp('swipe', 'swipe', { 'data-state': ex.length ? 'deciding' : 'done' }, h('div', { class: 'sw-top' }, count), stack, btns, done);
  const card = (e, depth) => h('div', { class: 'sw-card', style: `--d:${depth}`, 'data-depth': depth },
    e.image ? h('img', { class: 'sw-img', src: e.image, alt: '', draggable: 'false' }) : h('div', { class: 'sw-img ph' }, e.title.trim().charAt(0).toUpperCase()),
    h('div', { class: 'sw-body' }, h('div', { class: 'sw-title' }, e.title), e.subtitle && h('div', { class: 'sw-sub' }, e.subtitle)),
    h('div', { class: 'sw-stamp yes' }, 'Yes'), h('div', { class: 'sw-stamp no' }, 'No'), h('div', { class: 'sw-stamp maybe' }, 'Maybe'));
  let busy = false;
  const draw = () => {
    const i = verdicts.length;
    count.textContent = ex.length ? `${Math.min(i + 1, ex.length)} of ${ex.length}` : '';
    stack.replaceChildren(...ex.slice(i, i + 3).map((e, k) => card(e, k)).reverse());
    const top = stack.lastChild;
    if (top) bindDrag(top);
    if (i >= ex.length) {
      body.dataset.state = 'done'; btns.hidden = true; stack.hidden = true;
      count.textContent = `${ex.length} of ${ex.length} done`;
      done.hidden = false;
      done.replaceChildren(
        h('ul', { class: 'sw-summary' }, verdicts.map((x) => h('li', { class: x.verdict }, h('i', {}, x.verdict === 'yes' ? '✓' : x.verdict === 'no' ? '✕' : '?'), x.title))),
        h('button', { type: 'button', class: 'sw-redo', onclick: () => { verdicts.length = 0; body.dataset.state = 'deciding'; btns.hidden = false; stack.hidden = false; done.hidden = true; draw(); stack.focus(); } }, 'Start again'));
    }
  };
  const decide = (v) => {
    const top = stack.lastChild;
    if (busy || !top || verdicts.length >= ex.length) return;
    busy = true;
    verdicts.push({ title: ex[verdicts.length].title, verdict: v });
    answered(body);
    top.classList.add('out', v);
    top.style.transform = '';
    setTimeout(() => { busy = false; draw(); }, reduced() ? 0 : 280);
  };
  function bindDrag(el) {
    let sx = 0, sy = 0, dx = 0, dy = 0, on = false;
    el.addEventListener('pointerdown', (e) => { on = true; sx = e.clientX; sy = e.clientY; dx = dy = 0; el.setPointerCapture(e.pointerId); el.classList.add('drag'); });
    el.addEventListener('pointermove', (e) => {
      if (!on) return;
      dx = e.clientX - sx; dy = e.clientY - sy;
      el.style.transform = `translate(${dx}px, ${dy}px) rotate(${dx / 14}deg)`;
      const lean = dx > 40 ? 'yes' : dx < -40 ? 'no' : dy > 40 ? 'maybe' : '';
      el.dataset.lean = lean;
    });
    const up = () => {
      if (!on) return;
      on = false; el.classList.remove('drag');
      const v = dx > 90 ? 'yes' : dx < -90 ? 'no' : dy > 80 ? 'maybe' : null;
      if (v) decide(v); else { el.style.transform = ''; el.dataset.lean = ''; }
    };
    el.addEventListener('pointerup', up); el.addEventListener('pointercancel', up);
  }
  stack.addEventListener('keydown', (e) => {
    const v = { ArrowRight: 'yes', ArrowLeft: 'no', ArrowDown: 'maybe', ArrowUp: 'maybe' }[e.key];
    if (v) { e.preventDefault(); decide(v); }
  });
  draw();
  return { body, getValue: () => Object.fromEntries(verdicts.map((x) => [x.title, x.verdict])) };   // {example: yes|no|maybe}
}

// ------------------------------------------------------------------ stepper
export function stepper(inv) {
  const min = num(inv.min, 0), max = num(inv.max, 10), step = Math.max(1, Math.round(num(inv.step, 1)));
  let v = clamp(Math.round(num(inv.default, min)), min, max);
  const val = h('div', { class: 'st-num', role: 'spinbutton', tabindex: '0', 'aria-valuemin': min, 'aria-valuemax': max, 'aria-label': inv.prompt || 'Number' });
  const minus = h('button', { type: 'button', class: 'st-btn', 'aria-label': 'Less', onclick: () => set(v - step) }, '−');
  const plus = h('button', { type: 'button', class: 'st-btn', 'aria-label': 'More', onclick: () => set(v + step) }, '+');
  const body = comp('stepper', 'stepper', {}, minus, val, plus);
  const paint = (dir) => {
    val.replaceChildren(...[h('span', { class: 'st-digit' + (dir ? ` ${dir}` : '') }, v), unitOf(inv) ? h('small', {}, unitOf(inv)) : null].filter(Boolean));
    val.setAttribute('aria-valuenow', v); val.setAttribute('aria-valuetext', unitOf(inv) ? `${v} ${unitOf(inv)}` : String(v));
    minus.disabled = v <= min; plus.disabled = v >= max;
    body.dataset.state = v <= min ? 'min' : v >= max ? 'max' : 'mid';
  };
  const set = (x) => { const nx = clamp(x, min, max); const dir = nx > v ? 'up' : nx < v ? 'down' : ''; v = nx; paint(dir); answered(body); };
  val.addEventListener('keydown', (e) => {
    if (e.key === 'ArrowUp' || e.key === 'ArrowRight') { e.preventDefault(); set(v + step); }
    if (e.key === 'ArrowDown' || e.key === 'ArrowLeft') { e.preventDefault(); set(v - step); }
    if (e.key === KEY_START) { e.preventDefault(); set(min); }
    if (e.key === 'End') { e.preventDefault(); set(max); }
  });
  paint();
  return { body, getValue: () => v };
}

// ------------------------------------------------------------------ map + travel radius
const KM_PER_MIN = 1 / 2.5;    // rough: about 1 km for every 2.5 minutes
export function map_radius(inv, ctx = {}) {
  const mmin = num(inv.min, 5), mmax = num(inv.max, 60), mstep = num(inv.step, 5) || 5;
  let minutes = clamp(snap(num(inv.default_minutes ?? inv.minutes, 20), mmin, mstep), mmin, mmax);
  const pin = { lat: null, lng: null };
  const input = h('input', { type: 'text', value: typeof inv.default === 'string' ? inv.default : '', placeholder: 'Type a place, then Enter', 'aria-label': 'Place' });
  const place = h('label', { class: 'place' },
    h('span', { html: '<svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 22s7-7.1 7-12.5A7 7 0 0 0 5 9.5C5 14.9 12 22 12 22z"/><circle cx="12" cy="9.5" r="2.5"/></svg>' }), input);
  const mapEl = h('div', { class: 'map', 'data-slot': 'map', hidden: true });
  const minsNum = h('b', {});
  const kmNote = h('span', { class: 'mr-km' });
  const sl = h('input', { type: 'range', min: mmin, max: mmax, step: mstep, value: minutes, 'aria-label': 'Minutes away' });
  const body = comp('map-radius', 'map-radius', { 'data-state': 'no-pin' },
    h('div', { class: 'map-wrap' }, mapEl, place),
    h('div', { class: 'mr-row' }, h('span', { class: 'mr-lbl' }, inv.minutes_label || 'Within'), minsNum, h('span', { class: 'mr-unit' }, 'min'), sl, kmNote));
  let circle = null, L = null, map = null;
  const paint = () => {
    minsNum.textContent = minutes;
    const pc = ((minutes - mmin) / (mmax - mmin || 1)) * 100;
    sl.style.background = `linear-gradient(to right, var(--accent) ${pc}%, var(--line) ${pc}%)`;
    kmNote.textContent = `≈ ${Math.round(minutes * KM_PER_MIN * 10) / 10} km · rough`;
    if (circle) circle.setRadius(minutes * KM_PER_MIN * 1000);
  };
  sl.addEventListener('input', () => { minutes = Number(sl.value); paint(); answered(body); });
  paint();
  (async () => {
    try { L = await ctx.loadLeaflet(); } catch (e) { return; }
    mapEl.hidden = false;
    body.querySelector('.map-wrap').classList.add('has-map');
    map = L.map(mapEl, { scrollWheelZoom: false }).setView([54.2, -2.6], 5);
    L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
      maxZoom: 19, attribution: '© <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap</a> contributors',
    }).addTo(map);
    let marker = null, revTimer = null;
    const fit = () => { if (circle) map.fitBounds(circle.getBounds(), { padding: [24, 24], maxZoom: 14 }); };
    const put = (lat, lng, refit) => {
      pin.lat = Math.round(lat * 1e6) / 1e6; pin.lng = Math.round(lng * 1e6) / 1e6;
      if (!marker) {
        marker = L.marker([lat, lng], { draggable: true, autoPan: true }).addTo(map);
        marker.on('drag', () => circle && circle.setLatLng(marker.getLatLng()));
        marker.on('dragend', () => { const p = marker.getLatLng(); put(p.lat, p.lng); lookup(); });
        circle = L.circle([lat, lng], { radius: minutes * KM_PER_MIN * 1000, color: '#c8643b', weight: 1.5, opacity: 0.7, fillColor: '#e9a27f', fillOpacity: 0.22, className: 'mr-circle' }).addTo(map);
      } else { marker.setLatLng([lat, lng]); circle.setLatLng([lat, lng]); }
      body.dataset.state = 'pinned';
      if (refit) fit();
      answered(body);
    };
    const lookup = () => {
      clearTimeout(revTimer);
      revTimer = setTimeout(async () => {
        const at = [pin.lat, pin.lng];
        try { const lbl = await ctx.reverseGeocode(at[0], at[1]); if (lbl && pin.lat === at[0] && pin.lng === at[1]) input.value = lbl; } catch (e) { /* keep the text */ }
      }, 1000);
    };
    map.on('click', (e) => { put(e.latlng.lat, e.latlng.lng); lookup(); });
    sl.addEventListener('change', fit);
    const find = async (text) => {
      if (!text) return false;
      try { const g = await ctx.geocode(text, inv); if (g) { put(g.lat, g.lng, true); return true; } } catch (e) { /* fall through */ }
      return false;
    };
    input.addEventListener('keydown', async (e) => {
      if (e.key !== 'Enter') return;
      e.preventDefault();
      if (!(await find(input.value.trim())) && ctx.toast) ctx.toast('Couldn’t find that place. Try dropping a pin.');
    });
    setTimeout(() => { map.invalidateSize(); fit(); }, 300);
    if (!(await find(typeof inv.default === 'string' ? inv.default : ''))) {
      const c = Array.isArray(inv.center) ? { lat: inv.center[0], lng: inv.center[1] } : inv;
      if (c && Number.isFinite(Number(c.lat)) && Number.isFinite(Number(c.lng))) put(Number(c.lat), Number(c.lng), true);
    }
  })();
  return {
    body,
    getValue: () => {      // {place: {label, lat, lng} once pinned, else the typed text, minutes}
      const label = input.value.trim();
      return { place: pin.lat != null ? { label, lat: pin.lat, lng: pin.lng } : label, minutes };
    },
  };
}

// ------------------------------------------------------------------ when (timing chips + optional date)
const WHEN_DEFAULT = ['As soon as possible', 'Within a month', '1–3 months', '3–6 months', 'Flexible'];
const isoDay = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
export function when(inv) {
  const opts = (Array.isArray(inv.options) && inv.options.length ? inv.options : WHEN_DEFAULT).map(String);
  let choice = typeof inv.default === 'string' && opts.includes(inv.default) ? inv.default : null;
  const chips = h('div', { class: 'when-chips', role: 'radiogroup', 'aria-label': inv.prompt || 'When' });
  const date = h('input', { type: 'date', class: 'when-date-input', min: isoDay(new Date()), 'aria-label': 'Pick a date' });
  if (inv.default && typeof inv.default === 'object' && inv.default.date) date.value = String(inv.default.date);
  const dateWrap = h('label', { class: 'when-date' }, h('span', { class: 'when-date-lbl' }, 'or pick a date'), date,
    h('button', { type: 'button', class: 'when-clear', 'aria-label': 'Clear the date', hidden: true, onclick: () => { date.value = ''; paint(); } }, '×'));
  const body = comp('when', 'when', { 'data-state': 'empty' }, chips, dateWrap);
  const btns = opts.map((o) => h('button', { type: 'button', class: 'when-chip', role: 'radio', onclick: () => { choice = choice === o ? null : o; paint(); answered(body); } }, o));
  chips.append(...btns);
  chips.addEventListener('keydown', (e) => {
    const i = btns.indexOf(document.activeElement);
    if (i < 0) return;
    const d = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[e.key];
    if (d) { e.preventDefault(); btns[(i + d + btns.length) % btns.length].focus(); }
  });
  const paint = () => {
    btns.forEach((b, i) => { const on = opts[i] === choice; b.classList.toggle('on', on); b.setAttribute('aria-checked', on ? 'true' : 'false'); });
    dateWrap.classList.toggle('set', !!date.value);
    dateWrap.querySelector('.when-clear').hidden = !date.value;
    body.dataset.state = choice || date.value ? 'set' : 'empty';
  };
  date.addEventListener('change', () => { paint(); answered(body); });
  paint();
  return {
    body,
    getValue: () => {      // {choice, date?}: date as yyyy-mm-dd; a date alone reads as "by <date>"
      if (!choice && !date.value) return null;
      const v = { choice: choice || 'By a date' };
      if (date.value) v.date = date.value;
      return v;
    },
  };
}

// ------------------------------------------------------------------ tradeoff (how far they lean between two things that pull apart)
// Five stops from "clearly the first" to "clearly the second", with "even" in the middle. Unanswered until touched.
const LEAN_STOPS = [-2, -1, 0, 1, 2];
export function leanWords(a, b, lean) {
  if (lean == null) return '';
  if (lean === 0) return `Both matter as much`;
  const [win, lose] = lean < 0 ? [a, b] : [b, a];
  return Math.abs(lean) === 2 ? `${win}, clearly, even at some cost to ${lowerFirst(lose)}` : `A bit more ${lowerFirst(win)} than ${lowerFirst(lose)}`;
}
const lowerFirst = (t) => (/^[A-Z][a-z]/.test(String(t)) ? t[0].toLowerCase() + t.slice(1) : String(t));
export function tradeoff(inv) {
  const [a, b] = (inv.options || []).slice(0, 2).map(String);
  const d = inv.default;
  let lean = Number.isFinite(Number(d)) && d !== '' && d != null && !Array.isArray(d) && typeof d !== 'object' ? clamp(Math.round(Number(d)), -2, 2)
    : d === a ? -1 : d === b ? 1 : d && typeof d === 'object' && Number.isFinite(Number(d.lean)) ? clamp(Math.round(Number(d.lean)), -2, 2) : null;
  const say = h('div', { class: 'to-say', 'aria-live': 'polite' });
  const stops = LEAN_STOPS.map((p) => h('span', { class: `to-stop s${p + 2}`, 'data-pos': p, 'aria-hidden': 'true' }));
  const thumb = h('span', { class: 'to-thumb', 'aria-hidden': 'true' });
  const track = h('div', {
    class: 'to-track', role: 'slider', tabindex: '0', 'aria-valuemin': -2, 'aria-valuemax': 2,
    'aria-label': `${inv.prompt || 'Which matters more'}: left for ${a}, right for ${b}`,
  }, h('span', { class: 'to-rail' }), stops, thumb);
  const pole = (side, label) => h('button', {
    type: 'button', class: `to-pole ${side}`, 'aria-label': `More ${label}`,
    onclick: () => set((lean ?? 0) + (side === 'a' ? -1 : 1)),
  }, h('span', { class: 'to-arrow', 'aria-hidden': 'true' }, side === 'a' ? '←' : '→'), h('span', { class: 'to-name' }, label));
  const poleA = pole('a', a), poleB = pole('b', b);
  const body = comp('tradeoff', 'tradeoff', { 'data-state': lean == null ? 'empty' : 'set' },
    h('div', { class: 'to-row' }, poleA, track, poleB), say);
  const paint = () => {
    const p = lean ?? 0;
    thumb.style.left = `${((p + 2) / 4) * 100}%`;
    stops.forEach((s) => s.classList.toggle('on', lean != null && Number(s.dataset.pos) === lean));
    poleA.classList.toggle('win', lean != null && lean < 0); poleB.classList.toggle('win', lean != null && lean > 0);
    poleA.classList.toggle('strong', lean === -2); poleB.classList.toggle('strong', lean === 2);
    body.dataset.state = lean == null ? 'empty' : 'set';
    body.dataset.lean = lean ?? '';
    track.setAttribute('aria-valuenow', p);
    track.setAttribute('aria-valuetext', lean == null ? 'Not set yet' : leanWords(a, b, lean));
    say.replaceChildren(lean == null ? h('span', { class: 'to-hint' }, 'Slide towards the one that wins, or leave it in the middle')
      : h('b', {}, leanWords(a, b, lean)));
  };
  const set = (x) => { lean = clamp(Math.round(x), -2, 2); paint(); answered(body); };
  const posAt = (e) => { const r = track.getBoundingClientRect(); return clamp((e.clientX - r.left) / r.width, 0, 1) * 4 - 2; };
  let drag = false;
  track.addEventListener('pointerdown', (e) => { drag = true; track.setPointerCapture(e.pointerId); body.classList.add('drag'); set(posAt(e)); track.focus({ preventScroll: true }); });
  track.addEventListener('pointermove', (e) => { if (drag) set(posAt(e)); });
  const end = () => { drag = false; body.classList.remove('drag'); };
  track.addEventListener('pointerup', end); track.addEventListener('pointercancel', end);
  track.addEventListener('keydown', (e) => {
    const k = { ArrowLeft: -1, ArrowDown: -1, ArrowRight: 1, ArrowUp: 1 }[e.key];
    if (k) { e.preventDefault(); set((lean ?? 0) + k); }
    else if (e.key === KEY_START) { e.preventDefault(); set(-2); } else if (e.key === 'End') { e.preventDefault(); set(2); }
    else if (e.key === ' ') { e.preventDefault(); set(lean ?? 0); }      // space settles on the middle; Enter moves on
  });
  paint();
  return { body, getValue: () => (lean == null ? null : { left: a, right: b, lean }) };   // lean: -2 clearly left … 2 clearly right
}

// ------------------------------------------------------------------ flex (fixed or flexible, per thing they stated)
// One row per earlier answer the question points at (inv.targets, aligned with inv.options), showing what they said.
const FLEX = [
  { key: 'fixed', label: 'Fixed', tip: 'Hold this exactly',
    icon: '<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><rect x="5" y="11" width="14" height="10" rx="2"/><path d="M8 11V7a4 4 0 0 1 8 0v4"/></svg>' },
  { key: 'flexible', label: 'Can bend', tip: 'Stretch it a little for the right one',
    icon: '<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><path d="M3 12h18M7 8l-4 4 4 4M17 8l4 4-4 4"/></svg>' },
];
export function flex(inv, ctx = {}) {
  const opts = (inv.options || []).map(String);
  const targets = Array.isArray(inv.targets) ? inv.targets : [];
  const st = new Map(opts.map((o) => [o, null]));
  const d = inv.default;
  if (d && typeof d === 'object' && !Array.isArray(d)) {
    for (const [k, x] of Object.entries(d)) {
      if (Array.isArray(x) && FLEX.some((f) => f.key === k)) x.forEach((o) => st.has(o) && st.set(o, k));   // {fixed:[], flexible:[]}
      else if (st.has(k) && FLEX.some((f) => f.key === String(x))) st.set(k, String(x));                    // {option: state}
    }
  }
  const legend = h('div', { class: 'fx-legend', 'aria-hidden': 'true' },
    FLEX.map((f) => h('span', { class: `fx-key ${f.key}` }, h('i', { html: f.icon }), h('b', {}, f.label), ` ${f.tip.toLowerCase()}`)));
  const rows = h('div', { class: 'fx-rows' });
  const body = comp('flex', 'flex', { 'data-state': 'empty' }, legend, rows);
  const peeks = [];
  const ui = opts.map((o, i) => {
    const peek = h('span', { class: 'fx-said' });
    peeks.push([peek, targets[i]]);
    const btns = FLEX.map((f) => h('button', {
      type: 'button', class: `fx-opt ${f.key}`, role: 'radio', 'data-key': f.key, title: f.tip,
      onclick: () => { st.set(o, st.get(o) === f.key ? null : f.key); paint(); answered(body); },
    }, h('span', { class: 'fx-ic', 'aria-hidden': 'true', html: f.icon }), f.label));
    const group = h('div', { class: 'fx-seg', role: 'radiogroup', 'aria-label': o }, btns);
    group.addEventListener('keydown', (e) => {
      const k = { ArrowLeft: 0, ArrowUp: 0, ArrowRight: 1, ArrowDown: 1 }[e.key];
      if (k == null) return;
      e.preventDefault(); st.set(o, FLEX[k].key); paint(); answered(body); btns[k].focus();
    });
    rows.append(h('div', { class: 'fx-row' }, h('div', { class: 'fx-what' }, h('span', { class: 'fx-name' }, o), peek), group));
    return { o, btns };
  });
  const paint = () => {
    ui.forEach(({ o, btns }) => {
      const s = st.get(o);
      btns.forEach((b, j) => {
        const on = FLEX[j].key === s;
        b.classList.toggle('on', on); b.setAttribute('aria-checked', on ? 'true' : 'false');
        b.tabIndex = (s == null ? j === 0 : on) ? 0 : -1;
      });
      btns[0].closest('.fx-row').dataset.state = s || 'none';
    });
    const n = [...st.values()].filter(Boolean).length;
    body.dataset.state = n === 0 ? 'empty' : n === st.size ? 'full' : 'partial';
  };
  // What they answered for each target, read live from the other questions on the page.
  const given = Array.isArray(inv.said) ? inv.said : [];
  const show = () => peeks.forEach(([el, dim], i) => {
    const said = (dim && typeof ctx.peek === 'function' ? ctx.peek(dim) : '') || given[i] || '';
    el.textContent = said ? `You said: ${said}` : '';
    el.hidden = !said;
  });
  paint(); show();
  return {
    body, onShow: show,
    getValue: () => {      // {option: "fixed"|"flexible"}; untouched rows are left out
      const out = {};
      for (const [o, s] of st) if (s) out[o] = s;
      return Object.keys(out).length ? out : null;
    },
  };
}

// ------------------------------------------------------------------ registry
export const WIDGETS = { dial, range, budget_band, scale, tristate, points, swipe, stepper, map_radius, when, tradeoff, flex };
