// The mascot: a little round friend in the Day board style (ink outline, hard shadow, soft 3D shading).
// It hops along the bottom of the start screen, its eyes follow the pointer, and a poke makes it wince.
// While the questions are being written it floats to the middle, gathers energy and thinks out loud;
// then it floats down and says the questions are ready. Domain-free: it only shows the words it is given.

import { createFurBall } from '/web/furball.js';

const SIZE = 88;
const reduce = () => window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;

function el(tag, cls, ...kids) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  kids.forEach((k) => e.append(k));
  return e;
}

export function createMascot() {
  const pupilL = el('i', 'm-pupil'), pupilR = el('i', 'm-pupil');
  const eyeL = el('span', 'm-eye l', pupilL), eyeR = el('span', 'm-eye r', pupilR);
  const mouth = el('span', 'm-mouth');
  const shine = el('span', 'm-shine');
  const face = el('div', 'm-face', eyeL, eyeR, mouth, el('span', 'm-blush l'), el('span', 'm-blush r'));
  const canvas = el('canvas', 'm-fur');
  const body = el('div', 'm-body', canvas, shine, face);
  body.setAttribute('role', 'img');
  body.setAttribute('aria-label', 'Gist, the mascot');
  const say = el('div', 'm-say');
  const hop = el('div', 'm-hop', body, say);      // the speech bubble rides along with each hop
  const ground = el('div', 'm-ground');
  const energy = el('div', 'm-energy', el('i'), el('i'), el('i'));
  const root = el('div', 'mascot', energy, ground, hop);
  root.hidden = true;
  const thoughts = el('div', 'm-thoughts');
  document.body.append(root, thoughts);

  // ------------------------------------------------------------ state
  let mode = 'hidden';            // hidden | roam | center | land | perch
  let perchEl = null, perchScale = 1.6;
  let x = 40, y = 0, s = 1;       // top-left of the mascot box, and its scale
  let vx = 34;                    // px/s while roaming
  let fur = null;                 // the furry 3D ball, once it has loaded
  let phase = 0;                  // hop phase 0..1
  let restUntil = 0, nextRest = performance.now() + 4000;
  let px = innerWidth / 2, py = innerHeight / 2;   // pointer
  let lookAt = null, lookUntil = 0;
  let last = performance.now();
  let raf = 0;
  let wince = 0;

  addEventListener('pointermove', (e) => { px = e.clientX; py = e.clientY; }, { passive: true });

  const floorY = () => innerHeight - SIZE - 28;
  const blink = () => { root.classList.add('blink'); setTimeout(() => root.classList.remove('blink'), 140); };
  (function blinkLoop() { setTimeout(() => { if (mode !== 'hidden' && !wince) blink(); blinkLoop(); }, 2600 + Math.random() * 2800); })();

  const POKES = ['Hey!', 'Hehe', 'Boop!', 'Oof', 'That tickles'];
  // Drag it anywhere; let go and it falls to the bottom with a couple of light bounces. A click is a small hop.
  let drag = null, hopAt = -1, sxv = 0, syv = 0, restEl = null, dropIn = false;
  const GRAVITY = 2600;
  body.addEventListener('pointerdown', (e) => {
    e.preventDefault();
    try { body.setPointerCapture(e.pointerId); } catch (err) { /* not a pointer the browser is tracking */ }
    drag = { id: e.pointerId, sx: e.clientX, sy: e.clientY, ox: e.clientX - x, oy: e.clientY - y, moved: false };
  });
  body.addEventListener('pointermove', (e) => {
    if (!drag || e.pointerId !== drag.id || mode !== 'roam') return;
    if (!drag.moved && Math.hypot(e.clientX - drag.sx, e.clientY - drag.sy) < 5) return;
    drag.moved = true; root.classList.add('dragging');
    const nx = Math.max(8, Math.min(innerWidth - SIZE - 8, e.clientX - drag.ox));
    const ny = Math.max(56, Math.min(innerHeight - SIZE - 12, e.clientY - drag.oy));
    x = nx; y = ny;
  });
  const endDrag = (e) => {
    if (!drag || e.pointerId !== drag.id) return;
    if (!drag.moved) { hopAt = performance.now(); blink(); } else { sxv = 0; syv = 0; }
    drag = null; root.classList.remove('dragging');
  };
  body.addEventListener('pointerup', endDrag);
  body.addEventListener('pointercancel', endDrag);
  void POKES; void wince;

  let sayT = null;
  function speak(text, ms = 2000) {
    say.textContent = text;
    root.classList.add('saying');
    clearTimeout(sayT);
    if (ms) sayT = setTimeout(() => root.classList.remove('saying'), ms);
  }

  // ------------------------------------------------------------ the loop
  function frame(now) {
    const dt = Math.min(0.05, (now - last) / 1000);
    last = now;
    let jump = 0, sx = 1, sy = 1;
    const still = reduce();

    if (mode === 'roam') {
      // It rests in its spot at the top of the start page (or bottom left if the page gives it none).
      // Let go after a drag and it springs back like an elastic band: a little overshoot, then settles.
      const rr = restEl && restEl.isConnected ? restEl.getBoundingClientRect() : null;
      const hx = rr && rr.width ? rr.left + rr.width / 2 - SIZE / 2 : innerWidth * 0.1;
      const hy = rr && rr.width ? rr.top + rr.height / 2 - SIZE / 2 : floorY();
      if (dropIn && rr && rr.width) { x = hx; y = -SIZE; sxv = 0; syv = 0; dropIn = false; }
      if (!drag || !drag.moved) {
        const K = 90, D = 9;                                    // spring stiffness and damping
        sxv += (K * (hx - x) - D * sxv) * dt; x += sxv * dt;
        syv += (K * (hy - y) - D * syv) * dt; y += syv * dt;
        const v = Math.hypot(sxv, syv);
        if (v > 40) { const st = Math.min(0.12, v / 6000); sx = 1 + st; sy = 1 - st; }   // stretches as it flies
      }
      s += (1 - s) * Math.min(1, dt * 6);
      if (Math.abs(sx - 1) < 0.001) { const b = still ? 0 : Math.sin(now / 900) * 0.012; sx = 1 + b; sy = 1 - b; }
      if (hopAt >= 0) { const p = (now - hopAt) / 380; if (p >= 1) hopAt = -1; else jump = Math.sin(Math.PI * p) * 18; }
    } else if (mode === 'perch') {
      // sit in the middle of an element on the page (follows it as the page scrolls)
      const pr = perchEl && perchEl.isConnected ? perchEl.getBoundingClientRect() : null;
      if (pr && pr.width) {
        const tx = pr.left + pr.width / 2 - SIZE / 2, ty = pr.top + pr.height / 2 - SIZE / 2;
        if (root.hidden) { x = tx; y = ty; s = perchScale; root.hidden = false; }
        const k = Math.min(1, dt * 5);
        x += (tx - x) * k; y += (ty - y) * k; s += (perchScale - s) * k;
      } else if (pr && !root.hidden) root.hidden = true;   // its spot is not shown at this width: step out of the way
      if (!still) jump = Math.sin(now / 520) * 5;
    } else if (mode === 'side') {
      // hovering in mid-air in the left margin, beside the page's column
      const tx = Math.max(28, Math.min(150, (innerWidth - 820) / 4) - SIZE / 2 + 20), ty = innerHeight * 0.4 - SIZE / 2;
      if (root.hidden) { root.hidden = false; }
      const k = Math.min(1, dt * 2.2);
      x += (tx - x) * k; y += (ty - y) * k; s += (1.25 - s) * k;
      if (!still) jump = Math.sin(now / 700) * 8;
    } else if (mode === 'center' || mode === 'land') {
      const tx = innerWidth / 2 - SIZE / 2;
      const ty = mode === 'center' ? innerHeight / 2 - SIZE / 2 - 10 : innerHeight * 0.52 - SIZE / 2;
      const ts = mode === 'center' ? 1.9 : 1.15;
      const k = Math.min(1, dt * (mode === 'center' ? 3.2 : 2.4));
      x += (tx - x) * k; y += (ty - y) * k; s += (ts - s) * k;
      if (!still) jump = Math.sin(now / 520) * 5;   // floating
    }

    // eyes: follow the pointer, or a thought as it appears
    const r = body.getBoundingClientRect();
    const cx = r.left + r.width / 2, cy = r.top + r.height * 0.42;
    let tx = px, ty = py;
    if (lookAt && now < lookUntil) { tx = lookAt[0]; ty = lookAt[1]; }
    const dx = tx - cx, dy = ty - cy, d = Math.hypot(dx, dy) || 1;
    const m = Math.min(1, d / 120) * 6;
    if (fur) {
      face.style.transform = `translate(${(dx / d) * m * 0.9}px, ${(dy / d) * m * 0.7}px)`;
      fur.look((dx / d) * Math.min(1, d / 200), (dy / d) * Math.min(1, d / 200));
    } else {
      const off = `translate(${(dx / d) * m}px, ${(dy / d) * m}px)`;
      pupilL.style.transform = off; pupilR.style.transform = off;
    }

    if (hopAt >= 0 && mode !== 'roam' && mode !== 'hidden') {                  // a small jump after a click
      const p = (now - hopAt) / 380;
      if (p >= 1) hopAt = -1; else jump += Math.sin(Math.PI * p) * 16;
    }
    root.style.transform = `translate3d(${x}px, ${y}px, 0) scale(${s})`;
    hop.style.transform = `translateY(${-jump}px) scale(${sx}, ${sy})`;
    ground.style.transform = `scale(${1 - Math.min(0.5, Math.abs(jump) / 140)})`;
    ground.style.opacity = String(1 - Math.min(0.6, Math.abs(jump) / 120));
    raf = requestAnimationFrame(frame);
  }
  const run = () => { if (!raf) { last = performance.now(); raf = requestAnimationFrame(frame); } if (fur) fur.start(); };
  const stop = () => { cancelAnimationFrame(raf); raf = 0; if (fur) fur.stop(); };
  createFurBall(canvas, { size: 360 }).then((f) => {
    if (!f) return;
    fur = f; root.classList.add('has-fur');
    if (raf) fur.start();
  });

  // ------------------------------------------------------------ thoughts
  // Up to ten ideas appear one at a time around the mascot, clockwise from the top, and stay.
  // Once the last one is up they wiggle now and then, to show the work is still going.
  let thinkT = null, queue = [], shown = new Set(), seeded = false, slot = 0, wiggleT = null;
  const MAX_IDEAS = 10;
  // The ring fits the window: as wide and tall as it can be without touching the top bar or the caption,
  // with as many places (up to ten) as fit without any two cards overlapping.
  const CARD_W = 168, CARD_H = 128, GAP = 12;
  let ring = null;
  function layout() {
    const cx = innerWidth / 2, cy = innerHeight / 2 - 40;
    const rx = Math.max(160, Math.min(innerWidth / 2 - CARD_W / 2 - 16, 480));
    const ry = Math.max(120, Math.min(innerHeight / 2 - 40 - CARD_H / 2 - 74, innerHeight / 2 + 40 - CARD_H / 2 - 140, 260));
    for (let n = MAX_IDEAS; n >= 4; n--) {
      const pts = Array.from({ length: n }, (_, i) => { const a = -Math.PI / 2 + (i * 2 * Math.PI) / n; return [cx + Math.cos(a) * rx, cy + Math.sin(a) * ry]; });
      const clear = pts.every((p, i) => pts.every((q, j) => j <= i || Math.abs(p[0] - q[0]) >= CARD_W + GAP || Math.abs(p[1] - q[1]) >= CARD_H + GAP));
      if (clear || n === 4) return { n, pts };
    }
  }
  function slotAt(i) { if (!ring) ring = layout(); return ring.pts[i % ring.n]; }
  const capacity = () => { if (!ring) ring = layout(); return ring.n; };
  function startWiggle() {
    if (wiggleT) return;
    const wig = () => thoughts.querySelectorAll('.m-thought').forEach((t, i) => {
      t.classList.remove('wiggle'); void t.offsetWidth; t.style.animationDelay = `${i * 90}ms`; t.classList.add('wiggle');
    });
    wig(); wiggleT = setInterval(wig, 3200);
  }
  function popThought() {
    if (mode !== 'center') return;
    if (slot >= capacity() || !queue.length) { if (slot > 0 && !seeded) startWiggle(); return; }
    // an idea is a word, or {label, shot(), onClick()}: a live agent with its latest screen, opened on click
    const item = queue.shift();
    const word = keyOf(item);
    if (shown.has(word)) return;
    shown.add(word);
    const b = el('div', 'm-thought orbit', el('div', 'm-thumb'), el('span', 'm-thought-text', word));
    b.dataset.key = word;
    upgrade(b, item);
    thoughts.append(b);
    const [tx, ty] = slotAt(slot++);
    b.style.left = `${innerWidth / 2}px`; b.style.top = `${innerHeight / 2 - 10}px`;
    requestAnimationFrame(() => requestAnimationFrame(() => { b.classList.add('placed'); b.style.left = `${tx}px`; b.style.top = `${ty}px`; }));
    lookAt = [tx, ty]; lookUntil = performance.now() + 900;
    if (slot >= capacity()) setTimeout(startWiggle, 1400);
  }
  function upgrade(b, item) {
    if (typeof item !== 'object' || b.dataset.live) return;
    if (item.shot || item.onClick) b.dataset.live = '1';
    if (item.shot || item.status) {
      const thumb = b.querySelector('.m-thumb');
      const img = el('img', 'm-thought-shot'); img.alt = ''; img.hidden = true;
      const txt = el('span', 'm-status');
      thumb.append(img, txt); b.classList.add('has-shot');
      const paint = () => {
        if (!b.isConnected) { clearInterval(t); return; }
        const u = item.shot && item.shot();
        if (u && img.getAttribute('src') !== u) { img.src = u; img.hidden = false; txt.hidden = true; }
        const st = item.status && item.status();
        if (!u && st && txt.textContent !== st) { txt.textContent = st; txt.classList.remove('fresh'); void txt.offsetWidth; txt.classList.add('fresh'); }
      };
      const t = setInterval(paint, 800); paint();
    }
    if (item.onClick) {
      b.classList.add('clickable'); b.setAttribute('role', 'button'); b.tabIndex = 0; b.title = 'Watch this agent';
      b.addEventListener('click', item.onClick);
    }
  }
  const keyOf = (item) => (typeof item === 'string' ? item : (item && item.label) || '');
  const clearThoughts = () => { clearInterval(wiggleT); wiggleT = null; slot = 0; ring = null; thoughts.replaceChildren(); };

  // ------------------------------------------------------------ API
  return {
    // On the start page: rest in the element given (its spot above the heading), spring back there when let go.
    roam(spot) {
      const was = mode;
      mode = 'roam'; restEl = spot || null; root.classList.remove('aura');
      root.classList.remove('charging', 'centered');
      clearInterval(thinkT); clearThoughts();
      if (was === 'hidden' || root.hidden) dropIn = true;      // first appearance: drop in from just above its spot
      root.hidden = false;
      run();
    },
    // Float to the middle and gather energy; think about the words given (more can be added later).
    focus(initial = []) {
      mode = 'center'; root.classList.remove('aura');
      root.hidden = false; root.classList.add('charging', 'centered'); root.classList.remove('saying');
      queue = initial.filter(Boolean); shown = new Set(); clearThoughts();
      seeded = false;
      clearInterval(thinkT);
      thinkT = setInterval(popThought, 1200);
      setTimeout(popThought, 250);
      run();
    },
    think(more = []) {
      // a live agent whose name is already up (or waiting) upgrades that idea rather than adding another
      more.filter((w) => typeof w === 'object' && w).forEach((w) => {
        const k = keyOf(w), on = [...thoughts.querySelectorAll('.m-thought')].find((t) => t.dataset.key === k);
        if (on) upgrade(on, w);
        const qi = queue.findIndex((q) => keyOf(q) === k);
        if (qi >= 0 && typeof queue[qi] === 'string') queue[qi] = w;
      });
      const fresh = more.filter((w) => keyOf(w) && !shown.has(keyOf(w)) && !queue.some((q) => keyOf(q) === keyOf(w)));
      if (!fresh.length) return;
      if (seeded) { queue = []; seeded = false; clearThoughts(); shown = new Set(); }   // real ideas replace the opening "hmm"s
      queue.push(...fresh);
    },
    // Float down and say something; resolves once it has been said.
    land(text, ms = 1600) {
      mode = 'land';
      clearInterval(thinkT); clearInterval(wiggleT); wiggleT = null;
      root.classList.remove('charging');
      thoughts.querySelectorAll('.m-thought').forEach((b) => b.classList.add('out'));
      return new Promise((resolve) => setTimeout(() => { speak(text, 0); setTimeout(resolve, ms); }, 700));
    },
    // Sit in the middle of an element (e.g. a slot on the brief page).
    perch(target, scale = 1.6, opts = {}) {
      root.classList.toggle('aura', !!opts.aura);
      const same = mode === 'perch' && perchEl === target;
      mode = 'perch'; perchEl = target; perchScale = scale;
      if (same) return;
      clearInterval(thinkT); clearThoughts();
      root.classList.remove('charging', 'saying'); root.classList.add('centered');
      run();                         // glides over if it is already on screen, else appears there
    },
    // true while ideas it has been given are still waiting to appear
    get busy() { return mode === 'center' && slot < capacity() && queue.length > 0; },
    // Hover in the left margin (hidden when the screen is too narrow to have one).
    side() {
      if (innerWidth < 960) { this.hide(); return; }
      mode = 'side'; root.classList.remove('aura');
      clearInterval(thinkT); clearThoughts();
      root.classList.remove('charging', 'saying'); root.classList.add('centered');
      root.hidden = false;
      run();
    },
    // a small jump, e.g. as a new question comes up
    hop() { if (mode !== 'hidden') hopAt = performance.now(); },
    say: speak,
    hide() {
      mode = 'hidden';
      clearInterval(thinkT); clearThoughts();
      root.classList.remove('charging', 'centered', 'saying');
      root.hidden = true; stop();
    },
    get mode() { return mode; },
  };
}
