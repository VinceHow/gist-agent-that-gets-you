// Voice: a mic button that turns speech into text in a box, and a speaker button that reads a line aloud.
// The server does the speech work (ElevenLabs); the key never reaches the browser. Shown only when /api/health
// says voice: on. Domain-free.

const MAX_MS = 60000;      // a recording stops itself after a minute
const HOLD_MS = 350;       // held longer than this = push-to-talk; a quick tap = tap to start, tap to stop

const MIC_SVG = '<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="9" y="2" width="6" height="12" rx="3"/><path d="M5 10a7 7 0 0 0 14 0"/><path d="M12 17v5"/></svg>';
const SPEAK_SVG = '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M11 5 6 9H2v6h4l5 4V5z"/><path d="M15.5 8.5a5 5 0 0 1 0 7"/><path d="M19 5a10 10 0 0 1 0 14"/></svg>';
const STOP_SVG = '<svg width="16" height="16" viewBox="0 0 24 24" aria-hidden="true"><rect x="6" y="6" width="12" height="12" rx="2" fill="currentColor"/></svg>';

function el(tag, attrs = {}, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v == null || v === false) continue;
    if (k === 'class') e.className = v;
    else if (k === 'html') e.innerHTML = v;
    else e.setAttribute(k, v === true ? '' : v);
  }
  e.append(...kids.filter((k) => k != null));
  return e;
}

function pickType() {
  if (!window.MediaRecorder) return null;
  for (const t of ['audio/webm;codecs=opus', 'audio/webm', 'audio/mp4', 'audio/ogg;codecs=opus']) {
    try { if (MediaRecorder.isTypeSupported(t)) return t; } catch (e) { /* keep looking */ }
  }
  return '';
}

export function micSupported() {
  return !!(navigator.mediaDevices && navigator.mediaDevices.getUserMedia && window.MediaRecorder);
}

// Mic for a text box. opts.transcribe(blob) -> Promise<string> (lets mock mode skip the network); opts.toast(msg).
export function micButton(textarea, opts = {}) {
  const transcribe = opts.transcribe || serverTranscribe;
  const toast = opts.toast || (() => {});
  const label = el('span', { class: 'mic-label' }, 'Speak');
  const time = el('span', { class: 'mic-time', 'aria-hidden': 'true' });
  const btn = el('button', { type: 'button', class: 'mic-btn', 'data-component': 'voice-mic', 'data-state': 'idle',
    'aria-label': 'Speak your goal', 'aria-pressed': 'false', title: 'Hold to talk, or tap to start and tap to stop' },
  el('span', { class: 'mic-icon', html: MIC_SVG }), label, time);
  let rec = null, chunks = [], stream = null, started = 0, tick = null, cap = null, downAt = 0, mode = null;

  const set = (st, text) => {
    btn.dataset.state = st;
    btn.setAttribute('aria-pressed', st === 'listening' ? 'true' : 'false');
    label.textContent = text;
    btn.disabled = st === 'working';
  };
  const cleanup = () => {
    clearInterval(tick); clearTimeout(cap); time.textContent = '';
    if (stream) stream.getTracks().forEach((t) => t.stop());
    stream = null;
  };
  async function start() {
    if (rec) return;
    try { stream = await navigator.mediaDevices.getUserMedia({ audio: true }); } catch (e) {
      set('error', 'Mic blocked'); toast('Allow the microphone to speak your goal, or just type it.');
      setTimeout(() => set('idle', 'Speak'), 2500); return;
    }
    const type = pickType();
    try { rec = new MediaRecorder(stream, type ? { mimeType: type } : undefined); } catch (e) { rec = new MediaRecorder(stream); }
    chunks = [];
    rec.ondataavailable = (e) => { if (e.data && e.data.size) chunks.push(e.data); };
    rec.onstop = finish;
    rec.start(250);
    started = Date.now();
    set('listening', mode === 'hold' ? 'Listening… let go to stop' : 'Listening… tap to stop');
    tick = setInterval(() => { const s = Math.floor((Date.now() - started) / 1000); time.textContent = `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`; }, 250);
    cap = setTimeout(stop, MAX_MS);
  }
  function stop() { if (rec && rec.state !== 'inactive') rec.stop(); }
  async function finish() {
    const type = (rec && rec.mimeType) || 'audio/webm';
    rec = null; cleanup(); mode = null;
    const blob = new Blob(chunks, { type: type.split(';')[0] });
    if (blob.size < 1200) { set('idle', 'Speak'); toast('Didn’t catch that. Hold the mic and speak.'); return; }
    set('working', 'Writing it down…');
    try {
      const text = (await transcribe(blob)).trim();
      if (!text) { set('idle', 'Speak'); toast('Didn’t catch any words. Try again?'); return; }
      const before = textarea.value.trim();
      textarea.value = before ? `${before} ${text}` : text;
      textarea.dispatchEvent(new Event('input', { bubbles: true }));
      textarea.focus(); textarea.setSelectionRange(textarea.value.length, textarea.value.length);
      textarea.classList.remove('voiced'); void textarea.offsetWidth; textarea.classList.add('voiced');
      set('idle', 'Speak');
    } catch (e) {
      set('error', 'Try again'); toast('Couldn’t turn that into text. Type it instead?');
      setTimeout(() => set('idle', 'Speak'), 2500);
    }
  }
  // Press and hold to talk, or tap to start and tap again to stop.
  btn.addEventListener('pointerdown', (e) => {
    if (e.button !== 0 || btn.disabled) return;
    downAt = Date.now();
    if (rec) return;                     // second tap: handled on pointerup
    mode = 'hold'; start();
  });
  btn.addEventListener('pointerup', () => {
    if (!downAt) return;
    const held = Date.now() - downAt; downAt = 0;
    // A quick tap, or a release while the mic is still starting (the first-time permission prompt): keep listening
    // until the next tap.
    if (mode === 'hold' && (held < HOLD_MS || !rec)) { mode = 'tap'; if (rec) set('listening', 'Listening… tap to stop'); return; }
    stop();
  });
  btn.addEventListener('pointerleave', () => { if (downAt && mode === 'hold' && Date.now() - downAt >= HOLD_MS) { downAt = 0; stop(); } });
  btn.addEventListener('keydown', (e) => {          // keyboard: Space or Enter toggles
    if (e.key !== ' ' && e.key !== 'Enter') return;
    e.preventDefault();
    if (rec) stop(); else { mode = 'tap'; start(); }
  });
  btn.addEventListener('contextmenu', (e) => e.preventDefault());
  return btn;
}

async function serverTranscribe(blob) {
  const r = await fetch('/api/voice/stt', { method: 'POST', headers: { 'Content-Type': blob.type || 'audio/webm' }, body: blob });
  if (!r.ok) throw new Error('stt ' + r.status);
  return (await r.json()).text || '';
}

// Speaker button that reads `getText()` aloud. opts.speak(text) -> Promise<Blob> (for mock mode); opts.toast(msg).
export function speakButton(getText, opts = {}) {
  const speak = opts.speak || serverSpeak;
  const toast = opts.toast || (() => {});
  const label = el('span', {}, 'Listen');
  const btn = el('button', { type: 'button', class: 'speak-btn', 'data-component': 'voice-speak', 'data-state': 'idle', 'aria-label': 'Read this aloud' },
    el('span', { class: 'speak-icon', html: SPEAK_SVG }), label);
  let audio = null, url = null, lastText = null;
  const set = (st) => {
    btn.dataset.state = st;
    btn.querySelector('.speak-icon').innerHTML = st === 'playing' ? STOP_SVG : SPEAK_SVG;
    label.textContent = st === 'loading' ? 'One moment…' : st === 'playing' ? 'Stop' : 'Listen';
    btn.setAttribute('aria-label', st === 'playing' ? 'Stop reading' : 'Read this aloud');
  };
  btn.addEventListener('click', async () => {
    if (btn.dataset.state === 'playing') { audio.pause(); audio.currentTime = 0; set('idle'); return; }
    if (btn.dataset.state === 'loading') return;
    const text = (getText() || '').trim();
    if (!text) return;
    try {
      if (text !== lastText || !url) {
        set('loading');
        const blob = await speak(text);
        if (url) URL.revokeObjectURL(url);
        url = URL.createObjectURL(blob); lastText = text;
      }
      audio = new Audio(url);
      audio.onended = () => set('idle');
      await audio.play();
      set('playing');
    } catch (e) { set('idle'); toast('Couldn’t read that aloud just now.'); }
  });
  return btn;
}

async function serverSpeak(text) {
  const r = await fetch('/api/voice/tts', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ text }) });
  if (!r.ok) throw new Error('tts ' + r.status);
  return r.blob();
}
