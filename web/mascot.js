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
  let drag = null, spotX = null, vy = 0, squashUntil = 0;
  const GRAVITY = 2600;
  body.addEventListener('pointerdown', (e) => {
    e.preventDefault();
    body.setPointerCapture(e.pointerId);
    drag = { id: e.pointerId, sx: e.clientX, sy: e.clientY, ox: e.clientX - x, oy: e.clientY - y, moved: false };
  });
  body.addEventListener('pointermove', (e) => {
    if (!drag || e.pointerId !== drag.id) return;
    if (!drag.moved && Math.hypot(e.clientX - drag.sx, e.clientY - drag.sy) < 5) return;
    drag.moved = true; root.classList.add('dragging');
    const nx = Math.max(8, Math.min(innerWidth - SIZE - 8, e.clientX - drag.ox));
    const ny = Math.max(56, Math.min(innerHeight - SIZE - 12, e.clientY - drag.oy));
    x = nx; y = ny; vy = 0; spotX = nx / innerWidth;
  });
  const endDrag = (e) => {
    if (!drag || e.pointerId !== drag.id) return;
    if (!drag.moved) { vy = -330; blink(); }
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
            if (vy > 140) { vy = -vy * 0.26; squashUntil = now + 110; }   // a light bounce, smaller each time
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
    } else if (mode === 'center' || mode === 'land') {
      const tx = innerWidth / 2 - SIZE / 2;
      const ty = mode === 'center' ? innerHeight / 2 - SIZE / 2 - 10 : floorY() - 30;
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
  let thinkT = null, words = [], wi = 0, side = 0, seeded = false;
  function popThought() {
    if (mode !== 'center' || !words.length) return;
    const word = words[wi++ % words.length];
    const left = side++ % 2 === 0;
    const row = (Math.floor(side / 2) % 3) - 1;      // -1, 0, 1: above, level, below
    const b = el('div', 'm-thought' + (left ? ' left' : ' right'), el('span', 'm-thought-text', word), el('i', 'tail a'), el('i', 'tail b'));
    const cx = innerWidth / 2, cy = innerHeight / 2 - 10;
    const dx = Math.min(innerWidth * 0.3, 300) + Math.random() * 40;
    const bx = left ? cx - dx : cx + dx;
    const by = cy + row * 110 - 30 + Math.random() * 30;
    b.style.left = `${bx}px`; b.style.top = `${by}px`;
    thoughts.append(b);
    lookAt = [bx, by]; lookUntil = performance.now() + 700;
    setTimeout(() => b.classList.add('out'), 2600);
    setTimeout(() => b.remove(), 3100);
  }

  // ------------------------------------------------------------ API
  return {
    roam() {
      mode = 'roam';
      root.hidden = false; root.classList.remove('charging', 'centered');
      clearInterval(thinkT); thoughts.replaceChildren();
      if (root.dataset.placed !== '1') { x = innerWidth * 0.1; y = floorY(); root.dataset.placed = '1'; }
      run();
    },
    // Float to the middle and gather energy; think about the words given (more can be added later).
    focus(initial = []) {
      mode = 'center';
      root.hidden = false; root.classList.add('charging', 'centered'); root.classList.remove('saying');
      words = [...new Set(initial.filter(Boolean))]; wi = 0;
      seeded = true;
      clearInterval(thinkT);
      thinkT = setInterval(popThought, 1100);
      setTimeout(popThought, 500);
      run();
    },
    think(more = []) {
      const fresh = more.filter((w) => w && !words.includes(w));
      if (!fresh.length) return;
      if (seeded) { words = []; wi = 0; seeded = false; }   // real thoughts replace the opening "hmm"s
      fresh.forEach((w) => words.splice(wi % (words.length + 1), 0, w));
    },
    // Float down and say something; resolves once it has been said.
    land(text, ms = 1600) {
      mode = 'land';
      clearInterval(thinkT);
      root.classList.remove('charging');
      thoughts.querySelectorAll('.m-thought').forEach((b) => b.classList.add('out'));
      return new Promise((resolve) => setTimeout(() => { speak(text, 0); setTimeout(resolve, ms); }, 700));
    },
    // Sit in the middle of an element (e.g. a slot on the brief page).
    perch(target, scale = 1.6) {
      mode = 'perch'; perchEl = target; perchScale = scale;
      clearInterval(thinkT); thoughts.replaceChildren();
      root.classList.remove('charging', 'saying'); root.classList.add('centered');
      root.hidden = true;            // shown once the element is on the page
      run();
    },
    say: speak,
    hide() {
      mode = 'hidden';
      clearInterval(thinkT); thoughts.replaceChildren();
      root.classList.remove('charging', 'centered', 'saying');
      root.hidden = true; stop();
    },
    get mode() { return mode; },
  };
}
