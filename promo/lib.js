// Shared helpers for the promo clips. Every frame is drawn by renderAt(t), so the render is deterministic:
// nothing here uses CSS animations or real time.
window.G = (() => {
  const clamp = (x, a = 0, b = 1) => Math.min(b, Math.max(a, x));
  const p = (t, a, b) => clamp((t - a) / (b - a));
  const out = (x) => (x >= 1 ? 1 : 1 - Math.pow(2, -10 * x));
  const cubic = (x) => 1 - Math.pow(1 - x, 3);
  const inout = (x) => (x < 0.5 ? 4 * x * x * x : 1 - Math.pow(-2 * x + 2, 3) / 2);
  const lerp = (a, b, k) => a + (b - a) * k;

  // 0..1 visibility: rises in over din seconds from a, leaves over dout seconds ending at b
  const env = (t, a, b = 1e9, din = 0.55, dout = 0.4) => Math.min(out(p(t, a, a + din)), 1 - cubic(p(t, b - dout, b)));

  // fade + lift; leaving elements drift up, arriving ones rise from below
  function rise(el, t, a, b = 1e9, dy = 18) {
    const k = env(t, a, b);
    const leaving = t > b - 0.4;
    el.style.opacity = k;
    el.style.transform = `translateY(${(leaving ? -1 : 1) * (1 - k) * dy}px)`;
    el.style.visibility = k <= 0.001 ? 'hidden' : 'visible';
    return k;
  }
  const $ = (s) => document.querySelector(s);

  // split an element's text into one span per character, keeping inner markup
  function chars(el) {
    const list = [];
    const walk = (node) => {
      for (const child of [...node.childNodes]) {
        if (child.nodeType === 3) {
          const frag = document.createDocumentFragment();
          for (const ch of child.textContent) {
            const s = document.createElement('span');
            s.className = 'ch';
            s.textContent = ch;
            frag.appendChild(s);
            list.push(s);
          }
          child.replaceWith(frag);
        } else walk(child);
      }
    };
    walk(el);
    return list;
  }
  // show the first k (0..1) of the characters, with a caret after the last one while typing
  function type(list, k, caret = true) {
    const n = Math.round(list.length * clamp(k));
    list.forEach((s, i) => {
      s.style.visibility = i < n ? 'visible' : 'hidden';
      s.classList.toggle('cur', caret && i === n - 1 && k < 1);
    });
  }

  // keyframed value: keys = [[t, ...values]], eased between neighbours
  function track(t, keys) {
    if (t <= keys[0][0]) return keys[0].slice(1);
    for (let i = 0; i < keys.length - 1; i++) {
      const [t0, ...a] = keys[i];
      const [t1, ...b] = keys[i + 1];
      if (t <= t1) {
        const k = inout(p(t, t0, t1));
        return a.map((v, j) => lerp(v, b[j], k));
      }
    }
    return keys[keys.length - 1].slice(1);
  }

  // ---- the fur mascot (shell-textured sphere; same shaders as the app's mascot) ----
  const THREE_URL = 'https://cdnjs.cloudflare.com/ajax/libs/three.js/0.160.0/three.module.min.js';
  const SHELLS = 44;
  const VERT = `
uniform float uH; uniform float uLen; uniform float uTime; uniform vec3 uGrav;
varying vec3 vDir; varying vec3 vN; varying vec3 vView; varying float vH;
void main() {
  vec3 n = normalize(normal);
  vec3 p = position + n * uH * uLen;
  float k = uH * uH;
  p += (uGrav + vec3(sin(uTime * 1.4 + position.y * 3.0) * 0.25, 0.0, cos(uTime * 1.1 + position.x * 2.0) * 0.15)) * k * uLen;
  vDir = normalize(position); vH = uH; vN = normalize(normalMatrix * n);
  vec4 mv = modelViewMatrix * vec4(p, 1.0);
  vView = normalize(-mv.xyz);
  gl_Position = projectionMatrix * mv;
}`;
  const FRAG = `
uniform float uH; uniform float uDensity; uniform vec3 uRoot; uniform vec3 uTip; uniform vec3 uLight;
varying vec3 vDir; varying vec3 vN; varying vec3 vView; varying float vH;
float hash(vec3 p) { p = fract(p * 0.3183099 + 0.1); p *= 17.0; return fract(p.x * p.y * p.z * (p.x + p.y + p.z)); }
void main() {
  vec3 q = vDir * uDensity; vec3 cell = floor(q);
  vec3 jit = vec3(hash(cell), hash(cell + 7.13), hash(cell + 3.71)) - 0.5;
  vec3 c = cell + 0.5 + jit * 0.55;
  float len = mix(0.5, 1.0, hash(cell + 11.3));
  float d = length(q - c);
  float r = 0.78 * (1.0 - vH / len);
  if (vH > 0.0 && (vH > len || d > r)) discard;
  vec3 L = normalize(uLight);
  float diff = clamp(dot(vN, L) * 0.5 + 0.5, 0.0, 1.0);
  float ao = mix(0.72, 1.0, pow(vH, 0.6));
  float rim = pow(1.0 - max(dot(vN, vView), 0.0), 2.2);
  vec3 col = mix(uRoot, uTip, vH) * (0.68 + 0.42 * diff) * ao + vec3(1.0, 0.96, 0.85) * rim * 0.22 * vH;
  gl_FragColor = vec4(col, 1.0);
}`;

  async function furBall(canvas, px) {
    let THREE;
    try { THREE = await import(THREE_URL); } catch (e) { return null; }
    THREE.ColorManagement.enabled = false;
    let renderer;
    try {
      renderer = new THREE.WebGLRenderer({ canvas, alpha: true, antialias: true, premultipliedAlpha: false, preserveDrawingBuffer: true });
    } catch (e) { return null; }
    renderer.setPixelRatio(1);
    renderer.setSize(px, px, false);
    renderer.setClearColor(0x000000, 0);
    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(30, 1, 0.1, 20);
    camera.position.set(0, 0, 4.7);
    const shared = {
      uLen: { value: 0.24 }, uTime: { value: 0 }, uDensity: { value: 52 },
      uGrav: { value: new THREE.Vector3(0, -0.35, 0) },
      uRoot: { value: new THREE.Color('#eea21a') }, uTip: { value: new THREE.Color('#ffd447') },
      uLight: { value: new THREE.Vector3(-0.55, 0.85, 0.75) },
    };
    const geo = new THREE.SphereGeometry(1, 96, 64);
    const ball = new THREE.Group();
    for (let i = 0; i < SHELLS; i++) {
      const mat = new THREE.ShaderMaterial({ uniforms: { ...shared, uH: { value: i / (SHELLS - 1) } }, vertexShader: VERT, fragmentShader: FRAG });
      const m = new THREE.Mesh(geo, mat);
      m.renderOrder = i;
      ball.add(m);
    }
    ball.scale.set(1, 0.96, 1);
    scene.add(ball);
    return (t, lx, ly) => {
      ball.rotation.set(ly * 0.3, lx * 0.45, 0);
      shared.uTime.value = t;
      renderer.render(scene, camera);
    };
  }

  // the mascot element: fur canvas + face. draw(t, {x, y, size, look:[x,y], blink, o})
  async function mascot(root) {
    root.classList.add('mascot');
    root.innerHTML = `<div class="m-flat"></div><canvas class="m-fur"></canvas>
      <div class="m-face"><i class="eye l"></i><i class="eye r"></i><i class="mouth"></i><i class="blush l"></i><i class="blush r"></i></div>`;
    const draw = await furBall(root.querySelector('canvas'), 480);
    if (draw) root.classList.add('has-fur');
    const face = root.querySelector('.m-face');
    return {
      fur: !!draw,
      draw(t, { x, y, size, look = [0, 0], blink = false, o = 1, smile = 1 }) {
        root.style.opacity = o;
        root.style.visibility = o <= 0.001 ? 'hidden' : 'visible';
        root.style.left = `${x}px`;
        root.style.top = `${y}px`;
        root.style.width = root.style.height = `${size}px`;
        root.style.setProperty('--sz', `${size}px`);
        face.style.transform = `translate(${look[0] * size * 0.07}px, ${look[1] * size * 0.05}px)`;
        root.classList.toggle('blink', blink);
        root.style.setProperty('--smile', smile);
        if (draw) draw(t, look[0], look[1]);
      },
    };
  }

  async function ready() {
    await document.fonts.ready;
    await Promise.all([...document.images].map((im) => (im.complete ? 0 : new Promise((r) => { im.onload = im.onerror = r; }))));
  }

  // Deck mode: when the page sits in the presentation's iframe, the deck tells it which stretch of the
  // timeline to play ({from, to}) or where to jump ({jump}). While a slide holds, window.IDLE keeps
  // counting so the mascot stays alive; the video render never sets it, so the clips are unchanged.
  function deck(render) {
    if (window.parent === window) return;
    window.IDLE = 0;
    let raf = 0;
    let at = 0;
    const hold = () => {
      let last = performance.now();
      const step = (now) => {
        window.IDLE += (now - last) / 1000;
        last = now;
        render(at);
        raf = requestAnimationFrame(step);
      };
      raf = requestAnimationFrame(step);
    };
    addEventListener('message', (e) => {
      const m = e.data || {};
      cancelAnimationFrame(raf);
      if (m.jump != null) { at = m.jump; render(at); hold(); return; }
      if (m.from == null) return;
      const start = performance.now();
      const step = (now) => {
        at = Math.min(m.to, m.from + (now - start) / 1000);
        render(at);
        if (at < m.to) raf = requestAnimationFrame(step);
        else { parent.postMessage({ done: true }, '*'); hold(); }
      };
      raf = requestAnimationFrame(step);
    });
    parent.postMessage({ ready: true }, '*');
  }
  // the mascot's own clock: the timeline plus any time spent holding on a slide
  const live = (t) => t + (window.IDLE || 0);
  const idleBlink = () => (window.IDLE || 0) % 4.3 > 4.17;

  return { clamp, p, out, cubic, inout, lerp, env, rise, $, chars, type, track, mascot, ready, deck, live, idleBlink };
})();
