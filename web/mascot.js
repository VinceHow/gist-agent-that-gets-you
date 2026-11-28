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

// The drop, as a pose at time t (seconds): it falls `dist` px under gravity (stretching a little as it speeds up),
// lands with a soft squash, bounces once, small, and wobbles still. `up` is how far above its spot it is,
// `hop` the bounce height, sx/sy the squash. With reduced motion it simply fades in where it sits.
const FALL = 0.5, SQUASH = 0.16, BOUNCE = 0.3, WOBBLE = 0.34;
export function dropPose(t, dist, still) {
  if (still) { const a = Math.min(1, t / 0.28); return { up: 0, hop: 0, sx: 1, sy: 1, alpha: a, done: a >= 1 }; }
  let up = 0, hop = 0, sx = 1, sy = 1;
  if (t < FALL) {
    const p = t / FALL;
    up = dist * (1 - p * p);                                       // constant acceleration: slow at the top, fast at the floor
    const st = 0.1 * p * p; sx = 1 - st * 0.6; sy = 1 + st;        // a touch taller as it falls
  } else if ((t -= FALL) < SQUASH) {
    const p = t / SQUASH, k = Math.sin(Math.PI * p);                // squash in and out
    sx = 1 + 0.2 * k; sy = 1 - 0.18 * k;
  } else if ((t -= SQUASH) < BOUNCE) {
    const p = t / BOUNCE;
    hop = 14 * 4 * p * (1 - p);                                    // one small parabolic bounce
    const st = 0.05 * Math.cos(Math.PI * p); sx = 1 - st * 0.6; sy = 1 + st;
  } else if ((t -= BOUNCE) < WOBBLE) {
    const p = t / WOBBLE, k = Math.sin(Math.PI * 2 * p) * (1 - p) * 0.06;   // a soft wobble that dies away
    sx = 1 + k; sy = 1 - k;
  } else return { up: 0, hop: 0, sx: 1, sy: 1, alpha: 1, done: true };
  return { up, hop, sx, sy, alpha: 1, done: false };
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
  let fx = 0, fy = 0;             // where the face (or pupils) look, smoothed here rather than by a CSS transition
  let entry = null;               // the drop onto the start page: { t0, x, y } once it is ready to run

  addEventListener('pointermove', (e) => { px = e.clientX; py = e.clientY; }, { passive: true });

  const floorY = () => innerHeight - SIZE - 28;
  const blink = () => { root.classList.add('blink'); setTimeout(() => root.classList.remove('blink'), 140); };
  (function blinkLoop() { setTimeout(() => { if (mode !== 'hidden' && !wince) blink(); blinkLoop(); }, 2600 + Math.random() * 2800); })();

  const POKES = ['Hey!', 'Hehe', 'Boop!', 'Oof', 'That tickles'];
  // Drag it anywhere; let go and it falls to the bottom with a couple of light bounces. A click is a small hop.
  let drag = null, hopAt = -1, sxv = 0, syv = 0, restEl = null, dropIn = false, dropToken = 0;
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
    let jump = 0, sx = 1, sy = 1, airborne = 0;
    const still = reduce();

    if (mode === 'roam' && entry) {
      // The drop onto the start page: one fall, a squash, a little bounce, settled. Every pose is a function of the
      // time since it began, so a slow frame skips ahead on the same path instead of jerking.
      const pose = dropPose((now - entry.t0) / 1000, entry.y + SIZE + 24, still);
      x = entry.x; y = entry.y - pose.up; s = 1; sx = pose.sx; sy = pose.sy; jump = pose.hop;
      airborne = Math.min(1, pose.up / 120);                         // its shadow only shows as it nears the ground
      root.style.opacity = pose.alpha < 1 ? String(pose.alpha) : '';
      if (pose.done) { entry = null; sxv = 0; syv = 0; root.style.opacity = ''; if (furWaiting) wearFur(); }
    } else if (mode === 'roam') {
      // It rests in its spot at the top of the start page (or bottom left if the page gives it none).
      // Let go after a drag and it springs back like an elastic band: a little overshoot, then settles.
      const rr = restEl && restEl.isConnected ? restEl.getBoundingClientRect() : null;
      const hx = rr && rr.width ? rr.left + rr.width / 2 - SIZE / 2 : innerWidth * 0.1;
      const hy = rr && rr.width ? rr.top + rr.height / 2 - SIZE / 2 : floorY();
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
    // (worked out from its own position, not read back from the page: no layout read in the loop)
    const cx = x + SIZE / 2, cy = y + SIZE / 2 + (SIZE * s) * (0.42 - 0.5) - jump;
    let tx = px, ty = py;
    if (lookAt && now < lookUntil) { tx = lookAt[0]; ty = lookAt[1]; }
    const dx = tx - cx, dy = ty - cy, d = Math.hypot(dx, dy) || 1;
    const m = Math.min(1, d / 120) * 6;
    const wear = fur && root.classList.contains('has-fur');
    const kf = Math.min(1, dt * (wear ? 16 : 40));
    fx += ((dx / d) * m * (wear ? 0.9 : 1) - fx) * kf; fy += ((dy / d) * m * (wear ? 0.7 : 1) - fy) * kf;
    const off = `translate(${fx.toFixed(2)}px, ${fy.toFixed(2)}px)`;
    if (wear) {
      face.style.transform = off;
      fur.look((dx / d) * Math.min(1, d / 200), (dy / d) * Math.min(1, d / 200));
    } else {
      pupilL.style.transform = off; pupilR.style.transform = off;
    }

    if (hopAt >= 0 && mode !== 'roam' && mode !== 'hidden') {                  // a small jump after a click
      const p = (now - hopAt) / 380;
      if (p >= 1) hopAt = -1; else jump += Math.sin(Math.PI * p) * 16;
    }
    root.style.transform = `translate3d(${x}px, ${y}px, 0) scale(${s})`;
    hop.style.transform = `translateY(${-jump}px) scale(${sx}, ${sy})`;
    ground.style.transform = `scale(${1 - Math.min(0.5, Math.abs(jump) / 140)})`;
    ground.style.opacity = String((1 - Math.min(0.6, Math.abs(jump) / 120)) * (1 - airborne));
    raf = requestAnimationFrame(frame);
  }
  const run = () => { if (!raf) { last = performance.now(); raf = requestAnimationFrame(frame); } if (fur) fur.start(); };
  const stop = () => { cancelAnimationFrame(raf); raf = 0; if (fur) fur.stop(); };
  // The fur arrives when Three.js has loaded and its shaders are compiled (furball.js warms them up first).
  // If it is in before the mascot is shown, it simply appears furry. If it comes later, it never swaps mid-move:
  // it waits until the mascot is at rest, then the fur fades in with a little hop.
  let furWaiting = false;
  const furReady = createFurBall(canvas, { size: 360 }).then((f) => {
    if (!f) return null;
    fur = f;
    if (root.hidden || mode === 'hidden') { root.classList.add('has-fur'); face.style.transform = ''; }
    else wearFur();
    return f;
  });
  function wearFur() {
    if (!fur || root.classList.contains('has-fur')) return;
    if (entry || (drag && drag.moved)) { furWaiting = true; return; }
    furWaiting = false;
    pupilL.style.transform = ''; pupilR.style.transform = ''; fx = 0; fy = 0;
    root.classList.add('has-fur');
    if (raf) fur.start();
    if (!reduce() && canvas.animate) { canvas.animate([{ opacity: 0 }, { opacity: 1 }], { duration: 260, easing: 'ease-out' }); hopAt = performance.now(); }
  }
  addEventListener('pointerup', () => { if (furWaiting) setTimeout(wearFur, 0); });

  // Before the drop: wait (briefly) for what would otherwise move or change under it mid-fall: its spot laid out,
  // the page's fonts in, the page's own entrance animation over (its spot moves while that runs), and the fur.
  const wait = (p, ms) => Promise.race([p, new Promise((r) => setTimeout(r, ms))]);
  const nextFrame = () => new Promise((r) => requestAnimationFrame(() => r()));
  async function readyToDrop(spot, token) {
    const t0 = performance.now();
    while (!(spot && spot.isConnected && spot.getBoundingClientRect().width)) {   // the page is still swapping in
      if (token !== dropToken || performance.now() - t0 > 3000) return null;
      await nextFrame();
    }
    await nextFrame();                                         // one layout, so the fonts it needs have started loading
    const settled = [];
    for (let e = spot; e && e.getAnimations; e = e.parentElement) e.getAnimations().forEach((a) => settled.push(a.finished.catch(() => {})));
    await wait(Promise.all([document.fonts ? document.fonts.ready : null, ...settled, furReady]), 1400);
    if (token !== dropToken || mode !== 'roam' || !spot.isConnected) return null;
    const r = spot.getBoundingClientRect();
    return r.width ? { x: r.left + r.width / 2 - SIZE / 2, y: r.top + r.height / 2 - SIZE / 2 } : null;
  }

  // ------------------------------------------------------------ thoughts
  // Two kinds of idea. A live agent becomes a card (its latest screen, its name, a click to watch it); the cards
  // sit on an arc over the mascot, evenly spaced along it, and move apart as more arrive. Every other idea (a
  // word from the goal, a lens, a site) becomes a small pill in a row under the mascot.
  let thinkT = null, queue = [], shown = new Set(), seeded = false, wiggleT = null;
  let cards = [], pillsEl = null, pills = 0;
  const MAX_CARDS = 5, MAX_PILLS = 8;
  const CARD_W = 240, CARD_H = 196;
  const isLive = (item) => typeof item === 'object' && item && !!(item.shot || item.onClick);
  // a site written as a link or a long host becomes its short host name
  const tidy = (w) => {
    let t = String(w || '').trim();
    if (/^https?:\/\//i.test(t)) { try { t = new URL(t).hostname; } catch (e) { /* keep it */ } }
    return t.replace(/^www\./i, '');
  };
  const keyOf = (item) => tidy(typeof item === 'string' ? item : (item && item.label) || '');
  // Card size and the arc both fit the window: the arc runs from just above the mascot's left to its right,
  // clear of the top bar, and the cards shrink a little on a short window rather than overlap.
  const NARROW = () => innerWidth < 760;
  function arc() {
    let k = Math.max(0.7, Math.min(1, (innerHeight - 180) / 620));
    if (NARROW()) k = Math.min(k, Math.max(0.5, (innerWidth - 44) / (2 * CARD_W)));   // two cards side by side fit the screen
    const w = CARD_W * k, hh = CARD_H * k;
    const cx = innerWidth / 2, cy = innerHeight / 2 - 10;
    const rx = Math.max(w / 2 + 120, Math.min(innerWidth / 2 - w / 2 - 24, 470));
    const ry = Math.max(hh / 2 + 90, Math.min(cy - 74 - hh / 2 - 8, 300));
    return { k, cx, cy, rx, ry };
  }
  // n places evenly spaced by distance along the arc (not by angle, which bunches them at the ends)
  function spots(n) {
    const { k, cx, cy, rx, ry } = arc();
    if (NARROW()) {   // a phone has no room for the arc: rows of two across the top, clear of the mascot below
      const w = CARD_W * k, hh = CARD_H * k, gap = 12;
      return Array.from({ length: n }, (_, j) => {
        const row = Math.floor(j / 2), inRow = Math.min(2, n - row * 2), col = j % 2;
        const x = inRow === 1 ? cx : cx + (col === 0 ? -1 : 1) * (w / 2 + gap / 2);
        return [x, 70 + hh / 2 + row * (hh + gap)];
      });
    }
    if (n === 1) return [[cx, cy - ry]];
    // few cards sit closer together over the mascot; more spread down towards its sides
    const d = ((n === 2 ? 34 : n === 3 ? 20 : 10) * Math.PI) / 180, a0 = Math.PI + d, a1 = 2 * Math.PI - d, N = 240;
    const pts = [], len = [0];
    for (let i = 0; i <= N; i++) { const a = a0 + ((a1 - a0) * i) / N; pts.push([cx + Math.cos(a) * rx, cy + Math.sin(a) * ry]); }
    for (let i = 1; i <= N; i++) len.push(len[i - 1] + Math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1]));
    const total = len[N];
    return Array.from({ length: n }, (_, j) => {
      const want = (total * j) / (n - 1);
      let i = 0; while (i < N && len[i] < want) i++;
      return pts[i];
    });
  }
  function placeCards() {
    const { k } = arc();
    thoughts.style.setProperty('--card-k', String(k));
    const at = spots(cards.length);
    cards.forEach((b, i) => { b.style.left = `${at[i][0]}px`; b.style.top = `${at[i][1]}px`; });
  }
  function ensurePills() {
    if (pillsEl && pillsEl.isConnected) return pillsEl;
    pillsEl = el('div', 'm-pills'); thoughts.append(pillsEl); pills = 0;
    return pillsEl;
  }
  function placePills() {
    if (!pillsEl) return;
    const { cy } = arc();
    pillsEl.style.top = `${cy + 118}px`;
  }
  addEventListener('resize', () => { if (cards.length) placeCards(); placePills(); });
  function startWiggle() {
    if (wiggleT) return;
    const wig = () => thoughts.querySelectorAll('.m-thought.card, .m-pill').forEach((t, i) => {
      t.classList.remove('wiggle'); void t.offsetWidth; t.style.animationDelay = `${i * 90}ms`; t.classList.add('wiggle');
    });
    wig(); wiggleT = setInterval(wig, 3600);
  }
  const room = (item) => (isLive(item) ? cards.length < (NARROW() ? 2 : MAX_CARDS) : pills < MAX_PILLS);
  function popThought() {
    if (mode !== 'center') return;
    // the next idea that still has room (a full row of pills never holds up an agent's card)
    const i = queue.findIndex(room);
    if (i < 0) { if (cards.length || pills) startWiggle(); queue = queue.filter((q) => isLive(q)); return; }
    const item = queue.splice(i, 1)[0];
    const word = keyOf(item);
    if (!word || shown.has(word)) return;
    shown.add(word);
    if (isLive(item)) {
      const b = el('div', 'm-thought orbit card', el('div', 'm-thumb'), el('span', 'm-thought-text', word));
      b.dataset.key = word; b.title = word;
      upgrade(b, item);
      b.style.left = `${innerWidth / 2}px`; b.style.top = `${innerHeight / 2 - 10}px`;
      thoughts.append(b); cards.push(b);
      requestAnimationFrame(() => requestAnimationFrame(() => { b.classList.add('placed'); placeCards(); }));
      const [tx, ty] = spots(cards.length)[cards.length - 1];
      lookAt = [tx, ty]; lookUntil = performance.now() + 900;
    } else {
      const row = ensurePills(); placePills();
      const p = el('span', 'm-pill', word); p.dataset.key = word; p.title = word;
      row.append(p); pills++;
      requestAnimationFrame(() => requestAnimationFrame(() => p.classList.add('placed')));
      const r = row.getBoundingClientRect(); lookAt = [r.left + r.width / 2, r.top + 10]; lookUntil = performance.now() + 700;
    }
  }
  function upgrade(b, item) {
    if (typeof item !== 'object' || !item || b.dataset.live) return;
    if (!isLive(item)) return;
    b.dataset.live = '1';
    const thumb = b.querySelector('.m-thumb');
    if (!thumb) return;
    const img = el('img', 'm-thought-shot'); img.alt = ''; img.hidden = true;
    const txt = el('span', 'm-status'); txt.textContent = 'Starting…'; txt.classList.add('starting');
    const live = el('span', 'm-live', 'Live');
    const end = el('span', 'm-end'); end.hidden = true;
    thumb.append(img, txt, live, end);
    // keep repainting until the card leaves the page (it is built before it is added, so wait for that first)
    let placed = false;
    const paint = () => {
      if (!b.isConnected) { if (placed) clearInterval(t); return; }
      placed = true;
      const u = item.shot && item.shot();
      // swap the picture only once the new one has loaded, so it never flashes blank
      if (u && b.dataset.want !== u) {
        b.dataset.want = u;
        const next = new Image();
        next.onload = () => { if (b.dataset.want === u) { img.src = u; img.hidden = false; txt.hidden = true; } };
        next.src = u;
      }
      const st = item.status && item.status();
      if (img.hidden && st && txt.textContent !== st) {
        txt.textContent = st; txt.classList.remove('starting', 'fresh'); void txt.offsetWidth; txt.classList.add('fresh');
      }
      // "Live" only while the agent is at work; once it has finished, stopped or been skipped the card says so
      const state = item.state && item.state();
      const running = state === 'working' || state === 'asking';
      live.hidden = !running;
      const over = ['done', 'error', 'skipped'].includes(state);
      b.classList.toggle('finished', over);
      if (over && img.hidden) txt.classList.remove('starting');
      end.hidden = !over;
      if (over) end.textContent = state === 'done' ? 'Done' : state === 'skipped' ? 'Skipped' : 'Stopped';
    };
    const t = setInterval(paint, 500); paint();
    if (item.onClick) {
      b.classList.add('clickable'); b.setAttribute('role', 'button'); b.tabIndex = 0; b.title = `Watch ${keyOf(item)}`;
      b.addEventListener('click', item.onClick);
      b.addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); item.onClick(); } });
    }
  }
  const clearThoughts = () => { clearInterval(wiggleT); wiggleT = null; cards = []; pillsEl = null; pills = 0; thoughts.replaceChildren(); };

  // ------------------------------------------------------------ API
  return {
    // On the start page: rest in the element given (its spot above the heading), spring back there when let go.
    roam(spot) {
      const was = mode;
      mode = 'roam'; restEl = spot || null; root.classList.remove('aura');
      root.classList.remove('charging', 'centered');
      clearInterval(thinkT); clearThoughts();
      if (was === 'hidden' || root.hidden) dropIn = true;      // first appearance: drop in from above its spot
      if (!dropIn) { root.hidden = false; run(); return; }
      dropIn = false; root.hidden = true; entry = null;
      const token = ++dropToken;
      readyToDrop(restEl, token).then((at) => {
        if (token !== dropToken || mode !== 'roam') return;
        if (!at) { root.hidden = false; run(); return; }         // no spot to drop onto: just be there
        entry = { t0: performance.now(), ...at };
        const still = reduce();
        x = at.x; y = still ? at.y : -SIZE - 24; s = 1;
        root.style.transform = `translate3d(${x}px, ${y}px, 0) scale(1)`;
        if (still) root.style.opacity = '0';
        root.hidden = false;
        run();
      });
    },
    // Float to the middle and gather energy; think about the words given (more can be added later).
    focus(initial = []) {
      dropToken++; entry = null; root.style.opacity = ''; mode = 'center'; root.classList.remove('aura');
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
        const k = keyOf(w), on = [...thoughts.querySelectorAll('.m-thought.card')].find((t) => t.dataset.key === k);
        if (on) upgrade(on, w);
        // already up as a plain word: that pill gives way to the agent's card
        const pill = !on && pillsEl && [...pillsEl.children].find((t) => t.dataset.key === k);
        if (pill) { pill.remove(); pills--; shown.delete(k); }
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
      thoughts.querySelectorAll('.m-thought, .m-pill').forEach((b) => b.classList.add('out'));
      return new Promise((resolve) => setTimeout(() => { speak(text, 0); setTimeout(resolve, ms); }, 700));
    },
    // Sit in the middle of an element (e.g. a slot on the brief page).
    perch(target, scale = 1.6, opts = {}) {
      root.classList.toggle('aura', !!opts.aura);
      if (entry || mode === 'roam') { dropToken++; entry = null; root.style.opacity = ''; }
      const same = mode === 'perch' && perchEl === target;
      mode = 'perch'; perchEl = target; perchScale = scale;
      if (same) return;
      clearInterval(thinkT); clearThoughts();
      root.classList.remove('charging', 'saying'); root.classList.add('centered');
      run();                         // glides over if it is already on screen, else appears there
    },
    // true while ideas it has been given are still waiting to appear
    get busy() { return mode === 'center' && queue.some(room); },
    // Hover in the left margin (hidden when the screen is too narrow to have one).
    side() {
      if (innerWidth < 960) { this.hide(); return; }
      dropToken++; entry = null; root.style.opacity = ''; mode = 'side'; root.classList.remove('aura');
      clearInterval(thinkT); clearThoughts();
      root.classList.remove('charging', 'saying'); root.classList.add('centered');
      root.hidden = false;
      run();
    },
    // a small jump, e.g. as a new question comes up
    hop() { if (mode !== 'hidden') hopAt = performance.now(); },
    say: speak,
    hide() {
      dropToken++; entry = null; root.style.opacity = '';
      mode = 'hidden';
      clearInterval(thinkT); clearThoughts();
      root.classList.remove('charging', 'centered', 'saying');
      root.hidden = true; stop();
    },
    get mode() { return mode; },
  };
}
