// A furry 3D ball for the mascot, drawn with shell texturing: the sphere is drawn many times, each shell a
// little larger, and each keeps only the strand tips that reach that far out. Three.js (MIT) from cdnjs.
// Resolves to null if WebGL or the library is unavailable, so the caller can keep its flat look.

const THREE_URL = 'https://cdnjs.cloudflare.com/ajax/libs/three.js/0.160.0/three.module.min.js';
const SHELLS = 44;

const VERT = /* glsl */`
uniform float uH; uniform float uLen; uniform float uTime; uniform vec3 uGrav;
varying vec3 vDir; varying vec3 vN; varying vec3 vView; varying float vH;
void main() {
  vec3 n = normalize(normal);
  vec3 p = position + n * uH * uLen;
  float k = uH * uH;
  p += (uGrav + vec3(sin(uTime * 1.4 + position.y * 3.0) * 0.25, 0.0, cos(uTime * 1.1 + position.x * 2.0) * 0.15)) * k * uLen;
  vDir = normalize(position);
  vH = uH;
  vN = normalize(normalMatrix * n);
  vec4 mv = modelViewMatrix * vec4(p, 1.0);
  vView = normalize(-mv.xyz);
  gl_Position = projectionMatrix * mv;
}`;

const FRAG = /* glsl */`
uniform float uH; uniform float uDensity; uniform vec3 uRoot; uniform vec3 uTip; uniform vec3 uLight;
varying vec3 vDir; varying vec3 vN; varying vec3 vView; varying float vH;
float hash(vec3 p) { p = fract(p * 0.3183099 + 0.1); p *= 17.0; return fract(p.x * p.y * p.z * (p.x + p.y + p.z)); }
void main() {
  vec3 q = vDir * uDensity;
  vec3 cell = floor(q);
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

export async function createFurBall(canvas, opts = {}) {
  let THREE;
  try { THREE = await import(THREE_URL); } catch (e) { console.warn('fur: library unavailable', e); return null; }
  THREE.ColorManagement.enabled = false;   // the shader writes these colours as they are (no linear round trip)
  let renderer;
  try {
    renderer = new THREE.WebGLRenderer({ canvas, alpha: true, antialias: true, premultipliedAlpha: false });
  } catch (e) { console.warn('fur: no WebGL', e); return null; }
  const px = opts.size || 360;
  renderer.setPixelRatio(1);
  renderer.setSize(px, px, false);
  renderer.setClearColor(0x000000, 0);

  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(30, 1, 0.1, 20);
  camera.position.set(0, 0, 4.7);
  const shared = {
    uLen: { value: 0.24 }, uTime: { value: 0 }, uDensity: { value: opts.density || 52 },
    uGrav: { value: new THREE.Vector3(0, -0.35, 0) },
    uRoot: { value: new THREE.Color(opts.root || '#eea21a') }, uTip: { value: new THREE.Color(opts.tip || '#ffd447') },
    uLight: { value: new THREE.Vector3(-0.55, 0.85, 0.75) },
  };
  const geo = new THREE.SphereGeometry(1, 96, 64);
  const ball = new THREE.Group();
  for (let i = 0; i < SHELLS; i++) {
    const mat = new THREE.ShaderMaterial({
      uniforms: { ...shared, uH: { value: i / (SHELLS - 1) } },
      vertexShader: VERT, fragmentShader: FRAG, transparent: false,
    });
    const m = new THREE.Mesh(geo, mat);
    m.renderOrder = i;
    ball.add(m);
  }
  ball.scale.set(1, 0.96, 1);
  scene.add(ball);

  // Compile the shaders and draw once now, before anyone sees it, so the first visible frame has no stall.
  try {
    if (renderer.compileAsync) await renderer.compileAsync(scene, camera); else renderer.compile(scene, camera);
    renderer.render(scene, camera);
  } catch (e) { console.warn('fur: could not prepare', e); return null; }

  let rx = 0, ry = 0, tx = 0, ty = 0, raf = 0, last = performance.now(), t = 0;
  const frame = (now) => {
    const dt = Math.min(0.05, (now - last) / 1000); last = now; t += dt;
    rx += (tx - rx) * Math.min(1, dt * 5); ry += (ty - ry) * Math.min(1, dt * 5);
    ball.rotation.set(rx, ry, 0);
    shared.uTime.value = t;
    renderer.render(scene, camera);
    raf = requestAnimationFrame(frame);
  };
  return {
    // where it looks: -1..1 across and down
    look(x, y) { ty = Math.max(-1, Math.min(1, x)) * 0.45; tx = Math.max(-1, Math.min(1, y)) * 0.3; },
    start() { if (!raf) { last = performance.now(); raf = requestAnimationFrame(frame); } },
    stop() { cancelAnimationFrame(raf); raf = 0; },
  };
}
