// The mascot: a little round friend in the Day board style (ink outline, hard shadow, soft 3D shading).
// It hops along the bottom of the start screen, its eyes follow the pointer, and a poke makes it wince.
// While the questions are being written it floats to the middle, gathers energy and thinks out loud;
// then it floats down and says the questions are ready. Domain-free: it only shows the words it is given.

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
  const body = el('div', 'm-body', shine, eyeL, eyeR, mouth);
  body.setAttribute('role', 'img');
  body.setAttribute('aria-label', 'Gist, the mascot');
  const hop = el('div', 'm-hop', body);
  const ground = el('div', 'm-ground');
  const say = el('div', 'm-say');
  const energy = el('div', 'm-energy', el('i'), el('i'), el('i'));
  const root = el('div', 'mascot', energy, ground, hop, say);
  root.hidden = true;
  const thoughts = el('div', 'm-thoughts');
  document.body.append(root, thoughts);

  // ------------------------------------------------------------ state
  let mode = 'hidden';            // hidden | roam | center | land
  let x = 40, y = 0, s = 1;       // top-left of the mascot box, and its scale
  let vx = 70;                    // px/s while roaming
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
  body.addEventListener('pointerdown', (e) => {
    e.preventDefault();
    wince = performance.now() + 650;
    root.classList.add('wince');
    setTimeout(() => { if (performance.now() >= wince) root.classList.remove('wince'); }, 680);
    if (mode === 'roam') { phase = 0.02; vx = -vx * 1.3; restUntil = 0; }
    if (Math.random() < 0.6) speak(POKES[Math.floor(Math.random() * POKES.length)], 1100);
  });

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
      const fy = floorY();
      y += (fy - y) * Math.min(1, dt * 6);
      s += (1 - s) * Math.min(1, dt * 6);
      if (!still) {
        if (now > nextRest && now > restUntil) { restUntil = now + 1400 + Math.random() * 2200; nextRest = restUntil + 3500 + Math.random() * 5000; }
        if (now < restUntil) {
          phase = 0;
          const b = Math.sin(now / 260) * 0.025;   // breathing while it sits
          sx = 1 + b; sy = 1 - b;
        } else {
          phase = (phase + dt / 0.62) % 1;
          x += vx * dt;
          const maxX = innerWidth - SIZE - 16;
          if (x < 16) { x = 16; vx = Math.abs(vx); }
          if (x > maxX) { x = maxX; vx = -Math.abs(vx); }
          if (Math.random() < dt * 0.15) vx = -vx;
          jump = 64 * 4 * phase * (1 - phase);
          if (phase < 0.1 || phase > 0.92) { sx = 1.14; sy = 0.84; }          // squash on the ground
          else if (phase > 0.35 && phase < 0.65) { sx = 0.94; sy = 1.08; }   // stretch at the top
        }
      }
    } else if (mode === 'center' || mode === 'land') {
      const tx = innerWidth / 2 - SIZE / 2;
      const ty = mode === 'center' ? innerHeight / 2 - SIZE / 2 - 10 : floorY() - 30;
      const ts = mode === 'center' ? 1.9 : 1.15;
      const k = Math.min(1, dt * (mode === 'center' ? 3.2 : 2.4));
      x += (tx - x) * k; y += (ty - y) * k; s += (ts - s) * k;
      if (!still) jump = Math.sin(now / 420) * 7;   // floating
    }

    // eyes: follow the pointer, or a thought as it appears
    const r = body.getBoundingClientRect();
    const cx = r.left + r.width / 2, cy = r.top + r.height * 0.42;
    let tx = px, ty = py;
    if (lookAt && now < lookUntil) { tx = lookAt[0]; ty = lookAt[1]; }
    const dx = tx - cx, dy = ty - cy, d = Math.hypot(dx, dy) || 1;
    const m = Math.min(1, d / 120) * 6;
    const off = `translate(${(dx / d) * m}px, ${(dy / d) * m}px)`;
    pupilL.style.transform = off; pupilR.style.transform = off;

    root.style.transform = `translate3d(${x}px, ${y}px, 0) scale(${s})`;
    hop.style.transform = `translateY(${-jump}px) scale(${sx}, ${sy})`;
    ground.style.transform = `scale(${1 - Math.min(0.5, Math.abs(jump) / 140)})`;
    ground.style.opacity = String(1 - Math.min(0.6, Math.abs(jump) / 120));
    raf = requestAnimationFrame(frame);
  }
  const run = () => { if (!raf) { last = performance.now(); raf = requestAnimationFrame(frame); } };
  const stop = () => { cancelAnimationFrame(raf); raf = 0; };

  // ------------------------------------------------------------ thoughts
  let thinkT = null, words = [], wi = 0, side = 0;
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
      if (root.dataset.placed !== '1') { x = innerWidth * 0.18; y = floorY(); root.dataset.placed = '1'; }
      run();
    },
    // Float to the middle and gather energy; think about the words given (more can be added later).
    focus(initial = []) {
      mode = 'center';
      root.hidden = false; root.classList.add('charging', 'centered'); root.classList.remove('saying');
      words = [...new Set(initial.filter(Boolean))]; wi = 0;
      clearInterval(thinkT);
      thinkT = setInterval(popThought, 1100);
      setTimeout(popThought, 500);
      run();
    },
    think(more = []) {
      more.filter(Boolean).forEach((w) => { if (!words.includes(w)) words.splice(wi % (words.length + 1), 0, w); });
    },
    // Float down and say something; resolves once it has been said.
    land(text, ms = 1600) {
      mode = 'land';
      clearInterval(thinkT);
      root.classList.remove('charging');
      thoughts.querySelectorAll('.m-thought').forEach((b) => b.classList.add('out'));
      return new Promise((resolve) => setTimeout(() => { speak(text, 0); setTimeout(resolve, ms); }, 700));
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
