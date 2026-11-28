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
  let drag = null, spotX = null, vy = 0, squashUntil = 0, hopAt = -1;
  const GRAVITY = 2600;
  body.addEventListener('pointerdown', (e) => {
    e.preventDefault();
    body.setPointerCapture(e.pointerId);
    drag = { id: e.pointerId, sx: e.clientX, sy: e.clientY, ox: e.clientX - x, oy: e.clientY - y, moved: false };
  });
  body.addEventListener('pointermove', (e) => {
    if (!drag || e.pointerId !== drag.id || mode !== 'roam') return;
    if (!drag.moved && Math.hypot(e.clientX - drag.sx, e.clientY - drag.sy) < 5) return;
    drag.moved = true; root.classList.add('dragging');
    const nx = Math.max(8, Math.min(innerWidth - SIZE - 8, e.clientX - drag.ox));
    const ny = Math.max(56, Math.min(innerHeight - SIZE - 12, e.clientY - drag.oy));
    x = nx; y = ny; vy = 0; spotX = nx / innerWidth;
  });
  const endDrag = (e) => {
    if (!drag || e.pointerId !== drag.id) return;
    if (!drag.moved) { if (mode === 'roam') vy = -520; else hopAt = performance.now(); blink(); }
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
      // It sits still at the bottom (left, or wherever it was dropped), breathing; no wandering.
      // Off the ground it falls under gravity and lands with light, fading bounces.
      if (!drag || !drag.moved) {
        const fy = floorY();
        const hx = spotX != null ? spotX * innerWidth : innerWidth * 0.1;
        x += (Math.max(8, Math.min(innerWidth - SIZE - 8, hx)) - x) * Math.min(1, dt * 4);
        if (y < fy - 0.5 || vy < 0) {
          vy += GRAVITY * dt; y += vy * dt;
          if (y >= fy) {
            y = fy;
            if (vy > 110) { vy = -vy * 0.45; squashUntil = now + 110; }   // a light bounce, smaller each time
            else vy = 0;
          }
        } else { y = fy; vy = 0; }
      }
      s += (1 - s) * Math.min(1, dt * 6);
      const b = still ? 0 : Math.sin(now / 900) * 0.012;
      sx = 1 + b; sy = 1 - b;
      if (now < squashUntil) { sx = 1.07; sy = 0.93; }
    } else if (mode === 'perch') {
      // sit in the middle of an element on the page (follows it as the page scrolls)
      const pr = perchEl && perchEl.isConnected ? perchEl.getBoundingClientRect() : null;
      if (pr && pr.width) {
        const tx = pr.left + pr.width / 2 - SIZE / 2, ty = pr.top + pr.height / 2 - SIZE / 2;
        if (root.hidden) { x = tx; y = ty; s = perchScale; root.hidden = false; }
        const k = Math.min(1, dt * 5);
        x += (tx - x) * k; y += (ty - y) * k; s += (perchScale - s) * k;
      }
      if (!still) jump = Math.sin(now / 520) * 5;
    } else if (mode === 'side') {
      // hovering in mid-air in the left margin, beside the page's column
      const tx = Math.max(40, Math.min(150, (innerWidth - 820) / 4) - SIZE / 2 + 20), ty = innerHeight * 0.4 - SIZE / 2;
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

    if (hopAt >= 0 && mode !== 'roam') {                  // a small jump after a click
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
  function slotAt(i) {
    const a = -Math.PI / 2 + (i * 2 * Math.PI) / MAX_IDEAS;       // 12 o'clock, then clockwise
    const rx = Math.min(innerWidth * 0.33, 400), ry = Math.min(innerHeight * 0.27, 215);
    return [innerWidth / 2 + Math.cos(a) * rx, innerHeight / 2 - 10 + Math.sin(a) * ry];
  }
  function startWiggle() {
    if (wiggleT) return;
    const wig = () => thoughts.querySelectorAll('.m-thought').forEach((t, i) => {
      t.classList.remove('wiggle'); void t.offsetWidth; t.style.animationDelay = `${i * 90}ms`; t.classList.add('wiggle');
    });
    wig(); wiggleT = setInterval(wig, 3200);
  }
  function popThought() {
    if (mode !== 'center') return;
    if (slot >= MAX_IDEAS || !queue.length) { if (slot > 0 && !seeded) startWiggle(); return; }
    const word = queue.shift();
    if (shown.has(word)) return;
    shown.add(word);
    const b = el('div', 'm-thought orbit', el('span', 'm-thought-text', word));
    b.style.left = `${innerWidth / 2}px`; b.style.top = `${innerHeight / 2 - 10}px`;
    thoughts.append(b);
    const [tx, ty] = slotAt(slot++);
    requestAnimationFrame(() => requestAnimationFrame(() => { b.classList.add('placed'); b.style.left = `${tx}px`; b.style.top = `${ty}px`; }));
    lookAt = [tx, ty]; lookUntil = performance.now() + 900;
    if (slot >= MAX_IDEAS) setTimeout(startWiggle, 1400);
  }
  const clearThoughts = () => { clearInterval(wiggleT); wiggleT = null; slot = 0; thoughts.replaceChildren(); };

  // ------------------------------------------------------------ API
  return {
    roam() {
      mode = 'roam';
      root.hidden = false; root.classList.remove('charging', 'centered');
      clearInterval(thinkT); clearThoughts();
      if (root.dataset.placed !== '1') { x = innerWidth * 0.1; y = floorY(); root.dataset.placed = '1'; }
      run();
    },
    // Float to the middle and gather energy; think about the words given (more can be added later).
    focus(initial = []) {
      mode = 'center';
      root.hidden = false; root.classList.add('charging', 'centered'); root.classList.remove('saying');
      queue = [...new Set(initial.filter(Boolean))]; shown = new Set(); clearThoughts();
      seeded = true;
      clearInterval(thinkT);
      thinkT = setInterval(popThought, 1600);
      setTimeout(popThought, 700);
      run();
    },
    think(more = []) {
      const fresh = more.filter((w) => w && !shown.has(w) && !queue.includes(w));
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
    perch(target, scale = 1.6) {
      mode = 'perch'; perchEl = target; perchScale = scale;
      clearInterval(thinkT); clearThoughts();
      root.classList.remove('charging', 'saying'); root.classList.add('centered');
      root.hidden = true;            // shown once the element is on the page
      run();
    },
    // true while ideas it has been given are still waiting to appear
    get busy() { return mode === 'center' && slot < MAX_IDEAS && queue.length > 0; },
    // Hover in the left margin (hidden when the screen is too narrow to have one).
    side() {
      if (innerWidth < 1180) { this.hide(); return; }
      mode = 'side';
      clearInterval(thinkT); clearThoughts();
      root.classList.remove('charging', 'saying'); root.classList.add('centered');
      root.hidden = false;
      run();
    },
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
