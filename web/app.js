// Gist web client. Domain-free: everything shown comes from the API.
// ?mock=1 swaps the network for an in-page mock (generic demo data).

import { WIDGETS, isRuleOut, leanWords } from '/web/widgets.js';
import { micButton, micSupported, speakButton } from '/web/voice.js';
import { createMascot } from '/web/mascot.js';

const qs = new URLSearchParams(location.search);
// Stage switches: ?research=replay plays today's recorded research run (labelled) at ?speed= (default 8);
// ?scout=replay does the same for the scout. Everything else, including the actions, stays live.
const RESEARCH_MODE = (qs.has('replay') || qs.get('research') === 'replay') ? 'replay' : 'live';
const SCOUT_MODE = (qs.has('replay') || qs.get('scout') === 'replay') ? 'replay' : 'live';
const SPEED = Number(qs.get('speed')) || 8;
const MOCK = qs.has('mock');
const FAST = qs.has('fast');
// Privacy mode (default on; ?privacy=0 turns it off for private testing): nothing personal reaches the screen.
// Screens from the agents acting for you are blurred with no reveal, contact values become ••••, the calendar
// shows free slots only, and links to the live (unblurred) agent view are hidden on those cards.
const PRIVACY = qs.get('privacy') !== '0';
const MASK = '••••';
const unmask = (t) => (PRIVACY ? String(t ?? '').replace(/\[(you|card)\]/gi, MASK) : String(t ?? ''));
let mock = null;
const $app = document.getElementById('app');
const $dots = document.getElementById('dots');
const $right = document.getElementById('topbar-right');
const mascot = createMascot();

// Top right: settings and you. Settings holds what there is to set today: starting over, and privacy (always on here).
function topRight() {
  const ICON_GEAR = '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z"/></svg>';
  const ICON_USER = '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="8" r="4"/><path d="M4 21c0-4 3.6-7 8-7s8 3 8 7"/></svg>';
  const menu = h('div', { class: 'nav-menu', role: 'menu', hidden: true },
    h('a', { href: '/', role: 'menuitem', class: 'nav-item' }, 'Start over'),
    h('div', { class: 'nav-item static', role: 'menuitem', 'aria-disabled': 'true' }, PRIVACY ? 'Privacy: on' : 'Privacy: off',
      h('span', { class: 'nav-sub' }, 'Your details and the agents’ screens stay hidden')));
  const gear = h('button', { class: 'nav-btn', type: 'button', title: 'Settings', 'aria-label': 'Settings', 'aria-haspopup': 'menu',
    html: ICON_GEAR, onclick: (e) => { e.stopPropagation(); menu.hidden = !menu.hidden; } });
  const you = h('span', { class: 'nav-avatar', title: 'You', 'aria-label': 'You', role: 'img', html: ICON_USER });
  document.addEventListener('click', (e) => { if (!menu.hidden && !menu.contains(e.target)) menu.hidden = true; });
  $right.append(h('div', { class: 'nav' }, gear, you, menu));
}
setTimeout(topRight, 0);   // after the rest of this script has set up

const state = {
  pack: null, packs: [], session: null, invitation: null, progress: { asked: 0, total: 0 },
  ready: false, playback: null, run: null, screen: 'start',
};

// ---------------------------------------------------------------- helpers
// Stable hooks for styling: the first class of an element maps to data-component (see README-design.md).
const COMPONENTS = {
  start: 'goal-screen', 'goal-box': 'goal-input', example: 'goal-example',
  scout: 'scout-screen', 'facts-panel': 'scout-facts', 'fact-item': 'fact', 'scout-status': 'scout-status',
  survey: 'survey-screen', qcard: 'question-card', found: 'found-sidebar',
  'tot': 'widget-this-or-that', 'tot-card': 'option-card', choices: 'widget-choice', choice: 'option-button',
  'slider-wrap': 'widget-slider', rank: 'widget-rank', chips: 'widget-toggle-set', chip: 'toggle-chip',
  place: 'widget-map-pin', textarea: 'widget-text', 'line-wrap': 'widget-text',
  'plan-card': 'plan-card', 'plan-built-on': 'built-on', 'act-all': 'approve-all', 'memory-card': 'memory-card', 'remembered-tag': 'remembered-tag', 'pb-remembered': 'brief-remembered', 'pb-card': 'brief-card', 'pb-sec': 'brief-section', 'pb-focus': 'brief-focus',
  stage: 'stage', tile: 'agent-tile', pill: 'status-pill', checkpoint: 'checkin-card', 'cp-opt': 'checkin-option',
  results: 'choices', rcard: 'choice-card', 'rc-photo': 'choice-photo', glance: 'glance-row', 'glance-item': 'glance-item',
  'rc-why': 'why-line', 'cal-row': 'calendar-row', 'ac-mail': 'message-preview',
  'ac-shotbox': 'form-shot', 'co-summary': 'order-summary', 'act-handoff': 'pay-on-shop', 'rc-checked': 'checked-badge', 'act-done': 'act-summary-line', zoom: 'zoom', 'rc-evidence': 'evidence-toggle', 'rc-cta': 'choice-cta', 'ev-chip': 'evidence-chip', areas: 'areas-table', stats: 'stats-strip',
  'tile-shot': 'agent-shot', 'ev-thumb': 'evidence-thumb', 'tag-indicative': 'indicative-tag', 'serves': 'serves-tag',
  'ruled-out': 'ruled-out', 'by-priority': 'priority-table', 'more-detail': 'detail-toggle', 'run-summary': 'run-summary',
  step: 'run-step', 'step-back': 'back-link', 'step-next': 'next-button',
  acts: 'act-panel', 'act-card': 'act-card', 'act-btn': 'act-button', 'act-slots': 'act-slots', 'act-shot': 'act-shot',
  'act-needs': 'act-needs-you', 'act-step': 'act-step', 'act-summary': 'act-summary', 'act-sent': 'act-sent', 'act-fields': 'act-fields',
  safe: 'safety-note', timer: 'run-timer',
};
function h(tag, attrs = {}, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v == null || v === false) continue;
    if (k === 'class') { el.className = v; const c = COMPONENTS[v.split(' ')[0]]; if (c && !el.dataset.component) el.dataset.component = c; }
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
const cap = (s) => (s ? String(s).charAt(0).toUpperCase() + String(s).slice(1) : '');
const humanKey = (k) => cap(String(k).replace(/[_-]+/g, ' '));
const CURRENCY = new Set(['£', '$', '€', '¥']);
function fmtNum(v, unit) {
  const n = Number(v);
  const s = Number.isFinite(n) ? n.toLocaleString('en-GB') : String(v);
  if (!unit) return s;
  if (CURRENCY.has(unit)) return unit + s;
  return `${s} ${unit}`;
}
function toast(msg, ms = 2600) {
  const t = document.getElementById('toast');
  t.textContent = msg; t.hidden = false;
  clearTimeout(toast._t); toast._t = setTimeout(() => (t.hidden = true), ms);
}

// The steps along the top. A dot is a button once its step has been reached: back to look, forward again to where you were.
const STEPS = [['start', 'Your goal'], ['scout', 'Homework'], ['survey', 'Questions'], ['brief', 'Your brief'], ['run', 'Agents at work'], ['results', 'Your shortlist']];
const visited = {};   // step -> the screen last shown for it; a step that is not here cannot be jumped to
function setDots(active) {
  const i = STEPS.findIndex(([k]) => k === active);
  $dots.hidden = active === 'start';      // the steps along the top mean nothing until a journey has started
  $dots.replaceChildren(...STEPS.map(([k, label], j) => {
    const can = !!visited[k] && j !== i;
    return h('button', {
      type: 'button', class: 'dot' + (j < i ? ' done' : j === i ? ' now' : visited[k] ? ' seen' : ''),
      title: label, 'aria-label': label, 'aria-current': j === i ? 'step' : null, disabled: !can, onclick: () => goTo(k),
    });
  }), i >= 0 && h('span', { class: 'dot-label', 'aria-hidden': 'true' }, STEPS[i][1]));   // the dots are the journey's steps, not the questions
}

const inRun = (k) => k === 'run' || k === 'results';
function goTo(key) {
  const el = visited[key];
  if (!el || key === state.screen) return;
  const run = state.run;
  if (inRun(key) && run && run.el === el) {
    const step = key === 'run' ? 'agents' : (run.step === 'agents' ? 'shortlist' : run.step);
    if (!inRun(state.screen)) show(el, key, true);
    const moved = run.userMoved, same = step === run.step;
    goStep(run, step);
    if (same) run.userMoved = moved;   // coming back to where the run already was is not a move
    return;
  }
  // An earlier step can be done again until the agents have set off; after that it is there to read.
  el.querySelectorAll('button[data-redo]').forEach((b) => { b.textContent = b.dataset.redo; b.disabled = !!visited.run; });
  show(el, key, true);
}

function show(screenEl, dotKey, revisit) {
  if (!revisit) {   // moving on: whatever came after this step belongs to an older path
    const i = STEPS.findIndex(([k]) => k === dotKey);
    STEPS.forEach(([k], j) => { if (j > i) delete visited[k]; });
    visited[dotKey] = screenEl;
  }
  state.screen = dotKey;
  screenEl.dataset.screen = dotKey;
  setDots(dotKey);
  syncBrief(dotKey);
  // The mascot: free on the start screen, hovering on the left through the questions and the run,
  // and placed by the homework and brief screens themselves.
  if (dotKey === 'start') mascot.roam(screenEl.mascotSlot);
  else if (dotKey === 'survey' && screenEl.mascotSlot) mascot.perch(screenEl.mascotSlot, 1.45, { aura: true });
  else if (dotKey === 'run') { if (screenEl.mascotSlot) mascot.perch(screenEl.mascotSlot, 1.3, { aura: true }); else mascot.side(); }
  else if (dotKey !== 'scout' && dotKey !== 'brief') mascot.hide();
  const old = $app.firstElementChild;
  const put = () => {
    screenEl.classList.remove('leave');
    screenEl.classList.add('enter');
    $app.replaceChildren(screenEl);
    window.scrollTo({ top: 0 });
  };
  if (old) { old.classList.add('leave'); setTimeout(put, 200); } else put();
}

// ---------------------------------------------------------------- api
async function api(method, path, body) {
  if (MOCK) return mock.handle(method, path, body);
  const res = await fetch(path, {
    method, headers: body ? { 'Content-Type': 'application/json' } : undefined,
    body: body ? JSON.stringify(body) : undefined,
  });
  if (!res.ok) throw new Error(`${method} ${path} → ${res.status}`);
  return res.json();
}

function streamRun(runId, onEvent, opts = {}) {
  if (MOCK) return mock.stream(runId, onEvent);
  const until = opts.until || null;     // e.g. 'plan.ready': only that event ends the run
  // A run ends at run.done, unless it proposed actions (act.proposed): then it ends at act.closed.
  let seen = 0, finished = false, ended = false, acting = false, es, poll;
  const stop = () => { finished = true; es && es.close(); clearInterval(poll); };
  const handle = (ev) => {
    seen++; onEvent(ev);
    if (until ? ev.type === until : (ev.type === 'run.done' || ev.type === 'scout.done')) ended = true;
    if (until && ev.type === until) stop();
    if (ev.type === 'act.proposed') acting = true;
    if (ev.type === 'act.closed') stop();
  };
  const startPolling = () => {
    if (poll || finished) return;
    poll = setInterval(async () => {
      try {
        const { events = [] } = await api('GET', `/api/run/${runId}`);
        const wasEnded = ended;
        events.slice(seen).forEach(handle);
        if (wasEnded && ended && !acting) stop();   // one quiet poll after run.done with no actions
      } catch (e) { /* keep trying */ }
    }, 1200);
  };
  try {
    es = new EventSource(`/api/run/${runId}/stream`);
    es.onmessage = (m) => { try { handle(JSON.parse(m.data)); } catch (e) { console.warn('bad event', m.data); } };
    es.onerror = () => { if (finished) return; es.close(); if (ended && !acting) stop(); else startPolling(); };
  } catch (e) { startPolling(); }
  return () => { finished = true; es && es.close(); clearInterval(poll); };
}

// ---------------------------------------------------------------- screen 1: goal
async function screenStart() {
  setDots('start');
  $app.replaceChildren(h('div', { class: 'loading' }, h('div', { class: 'spinner' }), 'Getting ready…'));
  // Example goals come from the server; older servers only list packs, whose openings serve instead.
  state.examples = [];
  // Voice buttons show only when the server has a voice key (health says voice: on).
  if (state.voice == null) {
    try { state.voice = (await api('GET', '/api/health')).voice === 'on'; } catch (e) { state.voice = false; }
  }
  try {
    const ex = await api('GET', '/api/examples');
    state.examples = (Array.isArray(ex) ? ex : ex.examples || []).map((x) => (typeof x === 'string' ? x : x.text || x.goal || '')).filter(Boolean).slice(0, 5);
  } catch (e) { /* fall back below */ }
  state.packs = [];
  const want = qs.get('pack');
  if (!state.examples.length || want) {
    try { state.packs = await api('GET', '/api/packs'); } catch (e) {
      if (!state.examples.length) { $app.replaceChildren(h('div', { class: 'loading' }, 'Could not reach the server. Press ', h('kbd', {}, 'R'), ' for the recorded run.')); return; }
    }
  }
  if (!state.examples.length) state.examples = state.packs.map((p) => p.persona?.opening).filter(Boolean).slice(0, 3);
  state.pack = (want && state.packs.find((p) => p.name === want)) || null;      // ?pack= still works, but isn't needed
  renderStart();
}

function renderStart() {
  const chosen = state.pack;
  const ta = h('textarea', {
    class: 'goal-box', rows: 3,
    placeholder: chosen?.persona?.opening ? `e.g. “${chosen.persona.opening}”` : 'Say it the way you’d say it to a friend…',
  });
  if (chosen?.persona?.opening) ta.value = chosen.persona.opening;
  const go = h('button', { class: 'btn lg', 'data-redo': 'Go', onclick: () => submit() }, 'Go');
  const submit = () => {
    if (go.disabled) return;
    const goal = ta.value.trim() || (chosen?.persona?.opening || '');
    if (!goal) { ta.focus(); toast('Tell us in a sentence or two what you’re trying to do.'); return; }
    go.disabled = true;
    startSession(goal);
  };
  ta.addEventListener('keydown', (e) => { if (e.key === 'Enter' && (e.metaKey || e.ctrlKey || !e.shiftKey)) { e.preventDefault(); submit(); } });
  const examples = state.examples || [];
  const restSpot = h('div', { class: 'start-mascot', 'aria-hidden': 'true' });
  const el = h('section', { class: 'screen center' },
    h('div', { class: 'start' },
      restSpot,
      h('h1', {}, 'What are you trying to do?'),
      h('p', { class: 'goal' }, 'We’ll ask the right questions, then go and do the legwork.'),
      h('div', { class: 'goal-wrap' + (state.voice && micSupported() ? ' has-mic' : '') }, ta,
        state.voice && micSupported() && micButton(ta, { toast, transcribe: MOCK ? (b) => mock.transcribe(b) : undefined }), go),
      examples.length > 0 && h('div', { class: 'examples' },
        h('span', { class: 'ex-label' }, 'For example'),
        examples.map((text) => h('button', {
          class: 'example',
          onclick: (e) => { ta.value = text; ta.focus(); document.querySelectorAll('.example').forEach((x) => x.classList.toggle('on', x === e.currentTarget)); },
        }, `“${text}”`))),
    ));
  el.mascotSlot = restSpot;
  show(el, 'start');
  setTimeout(() => { ta.focus(); ta.setSelectionRange(ta.value.length, ta.value.length); }, 600);
}

// ---------------------------------------------------------------- screen 2: scout
async function startSession(goal) {
  try {
    const body = { goal };
    if (state.pack) body.pack = state.pack.name;
    if (SCOUT_MODE === 'replay') Object.assign(body, { mode: 'replay', speed: SPEED });
    const s = await api('POST', '/api/session', body);
    state.session = s.id;
    state.goal = goal;
    state.planning = !!s.planning;
    if (s.pack) state.pack = { ...(state.pack || {}), ...s.pack };
    screenScout(s.scout_run);
  } catch (e) { toast('Could not start: ' + e.message); renderStart(); }
}

function screenScout(scoutRun) {
  if (stopStream) stopStream();
  const stagesEl = h('div', { class: 'stages scout-tiles', 'data-slot': 'agents' });
  const factsEl = h('ul', { class: 'facts-live', 'data-slot': 'facts' });
  const dummy = () => h('span');
  const run = { id: scoutRun, kind: 'scout', stages: new Map(), agents: new Map(), t0: Date.now(), planned: false,
    els: { stagesEl, checkpoints: h('div'), modePill: dummy(), sub: dummy(), timer: dummy(), results: dummy() } };
  let scoutDone = false, surveyReady = null, advanced = false;
  const advance = () => {
    if (advanced || !surveyReady) return;
    if (visited.scout !== el) { advanced = true; clearInterval(poll); stop && stop(); return; }   // started over since
    if (state.planning && !planShownAt) return;          // the plan comes first, then the questions
    advanced = true;
    // The questions' topics are the last things it thinks about before it comes down.
    mascot.think((surveyReady.questions || []).map((q) => humanKey(q.dimension || '')).filter((w) => w && w.length < 28 && !/^(other|notes?|extra|anything else)$/i.test(w)));
    const thinkFor = Math.max(0, thinkingSince + (FAST ? 1200 : 4200) - Date.now());
    // Move on only while this homework is still the one on the path, and only when the user is looking at it.
    const goOn = async () => {
      if (visited.scout !== el) return;
      if (state.screen !== 'scout') { setTimeout(goOn, 400); return; }
      // let the ideas it already has finish appearing (never longer than ~12s), then come down
      const until = Date.now() + (FAST ? 1500 : 12000);
      while (mascot.busy && Date.now() < until) await new Promise((r) => setTimeout(r, 300));
      if (state.screen !== 'scout') return;
      await new Promise((r) => setTimeout(r, FAST ? 200 : 1200));
      caption.style.transition = 'opacity .4s ease'; caption.style.opacity = '0';
      await mascot.land((surveyReady.questions || []).length ? 'Your questions are ready!' : 'Nothing to ask: you said it all!', FAST ? 500 : 1500);
      if (visited.scout !== el || state.screen !== 'scout') return;
      screenSurvey(surveyReady);
    };
    setTimeout(() => { clearInterval(poll); stop && stop(); goOn(); }, Math.max(scoutDone ? 1200 : 400, thinkFor));
  };
  const planSlot = h('div', { class: 'plan-slot', 'data-slot': 'plan' });
  const memSlot = h('div', { class: 'memory-slot', 'data-slot': 'memory' });
  let planShownAt = 0;
  // The homework happens out of sight: the mascot floats to the middle, gathers energy and thinks out loud.
  // The plan, agent tiles and facts are still built (the questions and the run use them), just not shown.
  const caption = h('div', { class: 'scout-caption', role: 'status' },
    h('p', {}, 'Doing a little homework first…'),
    state.goal && h('p', { class: 'scout-goal' }, `“${state.goal}”`));
  const el = h('section', { class: 'screen scout' },
    h('h1', { class: 'sr-only' }, 'Doing a little homework first'),
    h('div', { class: 'scout-stage' }, caption),
    memSlot);   // in a corner, clear of the mascot and its ideas (under the caption on a narrow screen)
  show(el, 'scout');
  const thinkingSince = Date.now();
  const goalIdeas = [...new Set([
    ...(String(state.goal || '').match(/(?<=\s)[A-Z][\w'’-]+(?:\s+[A-Z][\w'’-]+)*/g) || []),
    ...(String(state.goal || '').match(/[£$€]\s?\d[\d,.]*\s?[kKmM]?/g) || []),
  ])].filter((w) => w.length > 2 && w.length < 28);
  mascot.focus(goalIdeas);
  const thinkOf = (d) => { if (!d) return; const w = [d.lens, d.name].filter((x) => x && String(x).length < 28 && !String(x).includes('{')); if (w.length) mascot.think(w); };

  const seenFacts = new Set();
  const addFacts = (facts) => {
    const fresh = facts.filter((f) => f && f.fact && !seenFacts.has(f.fact.toLowerCase()));
    fresh.forEach((f) => seenFacts.add(f.fact.toLowerCase()));
    if (!fresh.length) return;
    factsEl.querySelector('.fact-empty')?.remove();
    fresh.forEach((f, i) => setTimeout(() => factsEl.append(factItem(f)), i * 260));
  };
  // Each scout agent's findings as they arrive: subject, a one-line summary, and the site.
  const findingFacts = (ev) => {
    const d = ev.data || {};
    const rows = d.data && Array.isArray(d.data.findings) ? d.data.findings : [];
    const a = run.agents.get(d.source);
    const site = (a && a.info && a.info.name) || '';
    return rows.filter((r) => r && typeof r === 'object').map((r) => {
      const subject = String(r.subject || '').trim();
      const summary = String(r.summary || '').trim().replace(/\s+/g, ' ');
      const line = subject && summary ? `${subject}: ${summary}` : subject || summary;
      let host = '';
      try { host = r.url ? new URL(r.url).hostname.replace(/^www\./, '') : ''; } catch (e) { /* ignore */ }
      return { fact: line.length > 160 ? line.slice(0, 157).trimEnd() + '…' : line, source: r.site || site || host, url: r.url || '' };
    }).filter((f) => f.fact).slice(0, 6);
  };
  let stop = null;
  setTimeout(() => {
    stop = streamRun(scoutRun, (ev) => {
      if (ev.type === 'memory.recalled') {
        const facts = ((ev.data || {}).facts || []).map(String).filter(Boolean);
        if (facts.length) memSlot.replaceChildren(memoryCard(facts));
        return;
      }
      if (ev.type === 'plan.ready') {
        const pd = ev.data || {};
        planSlot.replaceChildren(planCard(pd)); planShownAt = Date.now();
        if (pd.title) state.pack = { ...(state.pack || {}), title: pd.title };
        mascot.think((Array.isArray(pd.lenses) ? pd.lenses : []).map((l) => l && l.lens).filter((w) => w && w.length < 28));
        if (state.planning) caption.firstChild.textContent = 'Writing your questions…';
        const built = [...new Set((Array.isArray(pd.built_on) ? pd.built_on : []).filter(Boolean))];
        if (built.length && !caption.querySelector('.plan-built-on')) caption.append(h('p', { class: 'plan-built-on' }, `Built on a past journey: ${built.join(', ')}`));
        if (surveyReady) setTimeout(advance, 50);
        return;
      }
      if (ev.type === 'scout.done' && state.planning) caption.firstChild.textContent = 'Planning how to tackle this…';
      if (ev.type === 'scout.done') {
        scoutDone = true; addFacts(ev.data?.facts || []);
        mascot.think((ev.data?.facts || []).map((f) => f.source).filter(Boolean));
        setTimeout(advance, 400); return;
      }
      if (ev.type === 'run.done' || ev.type === 'synthesis') return;
      onEvent(run, ev);
      // each scout agent becomes one of the mascot's ideas: its name, its latest screen, and a click to watch it
      const a = ev.data && ev.data.source ? run.agents.get(ev.data.source) : null;
      if (a && !a.bubbled) {
        a.bubbled = true;
        mascot.think([{
          label: tileTitle(a.info || ev.data || {}, ev.data.source),
          shot: () => (a.shotUrl ? shotSrc(a.shotUrl) : null),
          status: () => (a.stepEl ? a.stepEl.textContent : ''),
          state: () => a.status,
          onClick: () => { const live = a.link && a.link.querySelector('a'); if (live) window.open(live.href, '_blank', 'noopener'); else if (a.shotUrl) zoomImage(shotSrc(a.shotUrl)); },
        }]);
      }
      if (ev.type === 'agent.answer') {
        const found = findingFacts(ev);
        addFacts(found);
        // what each agent found becomes more ideas: the subjects it reports, and the sites it read
        mascot.think(found.flatMap((f) => [String(f.fact).split(':')[0], f.source]).map((w) => String(w || '').trim()).filter((w) => w && w.length < 28));
      }
    }, state.planning ? { until: 'plan.ready' } : {});
  }, 260);
  const poll = setInterval(async () => {
    try {
      const r = await api('GET', `/api/session/${state.session}/survey`);
      if (r.status === 'ready' && r.survey) { surveyReady = r.survey; if (scoutDone || Date.now() - run.t0 > 4000) advance(); }
    } catch (e) { /* keep polling */ }
  }, 1000);
}

// "Remembered": what memory brought back about this person, shown before anything is asked.
function memoryCard(facts) {
  return h('article', { class: 'memory-card', role: 'status' },
    h('div', { class: 'eyebrow' }, 'Gist remembers you'),
    h('ul', {}, facts.map((f) => h('li', { title: unmask(f) }, unmask(f)))),
    h('p', { class: 'memory-note' }, 'You can change or remove any of this on the brief.'));
}

// "Here's how I'll tackle this": the plan the agent wrote for this goal.
function planCard(p) {
  const lenses = Array.isArray(p.lenses) ? p.lenses : [];
  const nq = Array.isArray(p.questions) ? p.questions.length : Number(p.questions) || 0;
  const acts = (Array.isArray(p.actions) ? p.actions : []).map((a) => (typeof a === 'string' ? a : a.title || a.name || ''))
    .map((a) => (a.includes('{') ? a.split(':')[0].replace(/\{[^}]*\}/g, '').trim() : a)).filter(Boolean);
  const host = (u) => { try { return new URL(u).hostname.replace(/^www\./, ''); } catch (e) { return ''; } };
  return h('article', { class: 'plan-card', role: 'status' },
    h('div', { class: 'eyebrow' }, 'Here’s how I’ll tackle this'),
    p.title && h('h2', {}, p.title),
    p.planned === false && h('p', { class: 'plan-note' }, 'I couldn’t write a fresh plan for this, so I’m using a standard one.'),
    Array.isArray(p.built_on) && p.built_on.filter(Boolean).length > 0 && h('p', { class: 'plan-built-on' },
      `Built on a past journey: ${[...new Set(p.built_on.filter(Boolean))].join(', ')}`),
    lenses.length > 0 && h('ol', { class: 'plan-lenses' }, lenses.map((l) => h('li', {},
      h('b', {}, l.lens || ''), (l.name || l.url) && h('span', { class: 'plan-site' }, l.url
        ? h('a', { href: l.url, target: '_blank', rel: 'noopener' }, l.name || host(l.url)) : l.name)))),
    nq > 0 && h('p', { class: 'plan-q' }, `Then I’ll ask you ${nq} quick question${nq === 1 ? '' : 's'}.`),
    acts.length > 0 && h('div', { class: 'plan-acts' }, h('span', {}, 'And when you’re happy, I can:'),
      h('ul', {}, acts.map((a) => h('li', {}, a)))));
}

function factItem(f) {
  return h('li', { class: 'fact-item' },
    h('span', { class: 'fact-text' }, f.fact),
    f.source && (f.url
      ? h('a', { class: 'src', href: f.url, target: '_blank', rel: 'noopener' }, f.source)
      : h('span', { class: 'src' }, f.source)));
}

// ---------------------------------------------------------------- widgets
// The widget kit (web/widgets.js) handles its own widgets; anything unknown falls back to text below.
const widgetCtx = { fmtNum, toast, loadLeaflet, geocode: (t, inv) => geocode(t, inv), reverseGeocode: (a, b) => reverseGeocode(a, b) };
function buildWidget(inv) {
  const kit = WIDGETS[inv.widget];
  if (kit && Object.prototype.hasOwnProperty.call(WIDGETS, inv.widget)) {
    try { return kit(inv, widgetCtx); } catch (e) { console.warn('widget failed, using text', inv.widget, e); return buildWidget({ ...inv, widget: 'text' }); }
  }
  let getValue = () => null;
  let getExtra = null;
  let body;
  switch (inv.widget) {
    case 'this_or_that':
    case 'choice': {
      let picked = inv.default ?? null;
      const tot = inv.widget === 'this_or_that';
      const btns = (tot ? (inv.options || []).slice(0, 2) : (inv.options || [])).map((o, i) => h('button', {
        class: (tot ? 'tot-card' : 'choice') + (picked === o ? ' picked' : ''),
        onclick: (e) => {
          picked = o;
          btns.forEach((b) => b.classList.remove('picked'));
          e.currentTarget.classList.add('picked');
          e.currentTarget.closest('.qcard')?.classList.add('answered');
        },
      }, tot && Array.isArray(inv.images) && inv.images[i] ? h('img', { class: 'tot-img', src: inv.images[i], alt: '', loading: 'lazy' }) : null,
      tot ? h('span', { class: 'tot-glyph' }, i === 0 ? 'A' : 'B') : i < 26 ? h('span', { class: 'key-hint', 'aria-hidden': 'true' }, String.fromCharCode(65 + i)) : null,
      tot ? h('span', { class: 'tot-label' }, o) : o));
      body = tot ? h('div', { class: 'tot' }, btns, h('span', { class: 'tot-or' }, 'or')) : h('div', { class: 'choices' }, btns);
      getValue = () => picked;
      break;
    }
    case 'slider': {
      const min = Number(inv.min ?? 0), max = Number(inv.max ?? 100), step = Number(inv.step ?? 1);
      const def = Number(inv.default ?? Math.round((min + max) / 2 / step) * step);
      const num = h('div', { class: 'big-num' });
      const range = h('input', { type: 'range', min, max, step, value: def });
      const fuzzEl = h('div', { class: 'fuzz', 'aria-hidden': 'true' });
      // Double-click the handle to make the answer fuzzy: a soft band either side, sent as a range.
      let fuzzy = false;
      let fz = 0, fzRaf = 0;          // 0 = exact, 1 = fully fuzzy; eased between so the change is smooth
      const band = (v, k = 1) => {
        const f = Math.max(step, Math.round((v * 0.1) / step) * step) * k;
        return { lo: Math.max(min, v - f), hi: Math.min(max, v + f) };
      };
      const unit = (['null','none','undefined','n/a','-'].includes(String(inv.unit ?? '').trim().toLowerCase()) ? '' : (inv.unit || ''));
      const paint = () => {
        const v = Number(range.value);
        const at = (x) => ((x - min) / (max - min || 1)) * 100;
        const big = (x) => (CURRENCY.has(unit) || !unit ? fmtNum(x, unit) : [Number(x).toLocaleString('en-GB'), h('small', {}, unit)]);
        const { lo, hi } = band(v, fz);
        // the filled bar fades out across the band instead of stopping at the handle
        range.style.background = `linear-gradient(to right, var(--accent) ${at(lo)}%, var(--line) ${at(hi) + 0.01}%)`;
        fuzzEl.style.left = `${at(lo)}%`; fuzzEl.style.width = `${at(hi) - at(lo)}%`;
        wrap.style.setProperty('--fz', fz.toFixed(3));
        wrap.classList.toggle('is-fuzzy', fuzzy);
        if (fuzzy) {
          const full = band(v);
          num.replaceChildren(h('span', { class: 'about' }, 'about '), ...[big(v)].flat(),
            h('span', { class: 'fuzz-range' }, `${fmtNum(full.lo, unit)} to ${fmtNum(full.hi, unit)}`));
        } else num.replaceChildren(...[big(v)].flat());
      };
      const ease = () => {
        cancelAnimationFrame(fzRaf);
        const from = fz, to = fuzzy ? 1 : 0, t0 = performance.now(), dur = 520;
        const stepF = (now) => {
          const p = Math.min(1, (now - t0) / dur);
          fz = from + (to - from) * (1 - Math.pow(1 - p, 3));
          paint();
          if (p < 1) fzRaf = requestAnimationFrame(stepF);
        };
        fzRaf = requestAnimationFrame(stepF);
      };
      range.addEventListener('input', paint);
      range.addEventListener('dblclick', () => { fuzzy = !fuzzy; ease(); toast(fuzzy ? 'Fuzzy: a rough range around this.' : 'Back to an exact figure.'); });
      const wrap = h('div', { class: 'slider-wrap' }, num, h('div', { class: 'range-track' }, fuzzEl, range),
        h('div', { class: 'range-ends' }, h('span', {}, fmtNum(min, unit)), h('span', {}, fmtNum(max, unit))));
      paint();
      body = wrap;
      getValue = () => { const v = Number(range.value); if (!fuzzy) return v; const { lo, hi } = band(v); return { min: lo, max: hi }; };
      break;
    }
    case 'rank': {
      const items = [...(inv.options || [])];
      const list = h('ol', { class: 'rank' });
      let dragIdx = null;
      const move = (from, to) => {
        if (to < 0 || to >= items.length || from === to) return;
        const [x] = items.splice(from, 1); items.splice(to, 0, x); draw();
      };
      const draw = () => {
        list.replaceChildren(...items.map((o, i) => {
          const li = h('li', { draggable: 'true' },
            h('span', { class: 'n' }, i + 1), h('span', { class: 'lbl' }, o),
            h('button', { class: 'mv', 'aria-label': 'Move up', disabled: i === 0, onclick: () => move(i, i - 1) }, '↑'),
            h('button', { class: 'mv', 'aria-label': 'Move down', disabled: i === items.length - 1, onclick: () => move(i, i + 1) }, '↓'),
            h('span', { class: 'grip' }, '⋮⋮'));
          li.addEventListener('dragstart', (e) => { dragIdx = i; li.classList.add('dragging'); e.dataTransfer.effectAllowed = 'move'; e.dataTransfer.setData('text/plain', String(i)); });
          li.addEventListener('dragend', () => { li.classList.remove('dragging'); dragIdx = null; });
          li.addEventListener('dragover', (e) => { e.preventDefault(); li.classList.add('over'); });
          li.addEventListener('dragleave', () => li.classList.remove('over'));
          li.addEventListener('drop', (e) => { e.preventDefault(); li.classList.remove('over'); if (dragIdx != null) move(dragIdx, i); });
          return li;
        }));
      };
      draw();
      body = list;
      getValue = () => [...items];
      break;
    }
    case 'toggle_set': {
      // A list of things to love or rule out gets like / hard-no chips: {option: "nice"|"no"}.
      if (isRuleOut(inv)) return WIDGETS.tristate(inv, widgetCtx);
      const picked = new Set(Array.isArray(inv.default) ? inv.default : []);
      let none = false;
      const mark = '✓';
      const wrap = h('div', { class: 'chips' });
      const draw = () => {
        wrap.replaceChildren(
          ...(inv.options || []).map((o) => h('button', {
            class: 'chip' + (picked.has(o) ? ' on' : ''),
            onclick: () => { none = false; picked.has(o) ? picked.delete(o) : picked.add(o); draw(); },
          }, h('span', { class: 'tick' }, mark), o)),
          h('button', { class: 'chip none' + (none ? ' on' : ''), onclick: () => { none = !none; picked.clear(); draw(); } },
            h('span', { class: 'tick' }, '✓'), 'None of these'));
      };
      draw();
      body = wrap;
      getValue = () => [...picked];
      break;
    }
    case 'map_pin': {
      const input = h('input', { type: 'text', value: inv.default || '', placeholder: 'Type a place, then Enter' });
      const label = h('label', { class: 'place' },
        h('span', { html: '<svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 22s7-7.1 7-12.5A7 7 0 0 0 5 9.5C5 14.9 12 22 12 22z"/><circle cx="12" cy="9.5" r="2.5"/></svg>' }),
        input);
      const mapEl = h('div', { class: 'map', 'data-slot': 'map', hidden: true });
      body = h('div', { class: 'map-wrap' }, mapEl, label);
      const pin = { lat: null, lng: null };
      mountMap(inv, mapEl, input, pin);
      // str, or {label, lat, lng} once a pin is down
      getValue = () => (pin.lat != null ? { label: input.value.trim(), lat: pin.lat, lng: pin.lng } : input.value.trim());
      break;
    }
    default: {
      // A short answer gets one line (with tap-to-fill suggestions when the invitation has examples or options);
      // only a question that asks for a description gets the big box.
      const sugg = (Array.isArray(inv.examples) && inv.examples.length ? inv.examples : Array.isArray(inv.options) ? inv.options : [])
        .map((x) => (typeof x === 'string' ? x : x && (x.title || x.label))).filter(Boolean).slice(0, 6);
      const long = inv.long === true || (!sugg.length && /\b(describe|description|tell us|anything else|in your own words|explain|more about|what else|why)\b/i.test(inv.prompt || ''));
      if (long) {
        const ta = h('textarea', { class: 'textarea', placeholder: 'In your own words…' });
        if (typeof inv.default === 'string') ta.value = inv.default;
        body = ta;
        getValue = () => ta.value.trim();
        break;
      }
      if (sugg.length) {
        // Suggestions: pick any number; "Other" opens a line for your own words. Sent as one line of text.
        const picked = new Set();
        const input = h('input', { type: 'text', class: 'line-input', placeholder: 'In a few words…', 'aria-label': `${inv.prompt || 'Answer'}: other`, hidden: true });
        const other = h('button', { type: 'button', class: 'line-chip other', 'aria-pressed': 'false', onclick: () => {
          const on = !other.classList.contains('on');
          other.classList.toggle('on', on); other.setAttribute('aria-pressed', String(on)); input.hidden = !on;
          if (on) input.focus(); else input.value = '';
        } }, 'Other');
        const chips = sugg.map((t) => {
          const c = h('button', { type: 'button', class: 'line-chip', 'aria-pressed': 'false', onclick: () => {
            picked.has(t) ? picked.delete(t) : picked.add(t);
            c.classList.toggle('on', picked.has(t)); c.setAttribute('aria-pressed', String(picked.has(t)));
          } }, t);
          return c;
        });
        if (typeof inv.default === 'string' && inv.default) {
          const hit = chips.find((c) => c.textContent === inv.default);
          if (hit) hit.click(); else { other.click(); input.value = inv.default; }
        }
        body = h('div', { class: 'line-wrap multi' }, h('div', { class: 'line-chips' }, chips, other), input);
        getValue = () => [...sugg.filter((t) => picked.has(t)), !input.hidden && input.value.trim()].filter(Boolean).join(', ');
        break;
      }
      const input = h('input', { type: 'text', class: 'line-input', placeholder: 'A few words…', 'aria-label': inv.prompt || 'Answer' });
      if (typeof inv.default === 'string') input.value = inv.default;
      body = h('div', { class: 'line-wrap' }, input);
      getValue = () => input.value.trim();
    }
  }
  return { body, getValue, getExtra };
}

// ---------------------------------------------------------------- map widget (Leaflet + OpenStreetMap, Nominatim)
const LEAFLET = 'https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.9.4/';
let leafletP = null;
function loadLeaflet() {
  if (window.L) return Promise.resolve(window.L);
  if (leafletP) return leafletP;
  leafletP = new Promise((resolve, reject) => {
    document.head.append(h('link', { rel: 'stylesheet', href: LEAFLET + 'leaflet.min.css' }));
    const sc = h('script', { src: LEAFLET + 'leaflet.min.js' });
    sc.onload = () => (window.L ? resolve(window.L) : reject(new Error('no leaflet')));
    sc.onerror = () => reject(new Error('leaflet failed to load'));
    setTimeout(() => reject(new Error('leaflet timed out')), 8000);
    document.head.append(sc);
  });
  leafletP.catch(() => { leafletP = null; });
  return leafletP;
}

// Nominatim allows one request a second: every call goes through this queue.
let nomLast = 0, nomChain = Promise.resolve();
function nominatim(path, params) {
  const run = async () => {
    const wait = nomLast + 1100 - Date.now();
    if (wait > 0) await new Promise((r) => setTimeout(r, wait));
    nomLast = Date.now();
    const q = new URLSearchParams({ format: 'json', ...params });
    const r = await fetch(`https://nominatim.openstreetmap.org/${path}?${q}`, { headers: { 'Accept-Language': 'en' } });
    if (!r.ok) throw new Error('geocoder ' + r.status);
    return r.json();
  };
  const p = nomChain.then(run, run);
  nomChain = p.catch(() => {});
  return p;
}

function placeLabel(d) {
  const a = (d && d.address) || {};
  const first = d.name || a.road || a.railway || a.neighbourhood || a.suburb || a.hamlet || '';
  const town = a.city || a.town || a.village || a.municipality || a.county || '';
  const parts = [first, a.suburb && a.suburb !== first ? a.suburb : '', town].filter(Boolean);
  return [...new Set(parts)].slice(0, 3).join(', ') || d.display_name || '';
}

async function geocode(text, inv) {
  if (MOCK) return mock.geocode(text, inv);
  const r = await nominatim('search', { limit: 1, q: text });
  return r && r[0] ? { lat: Number(r[0].lat), lng: Number(r[0].lon) } : null;
}

async function reverseGeocode(lat, lng) {
  if (MOCK) return mock.reverse(lat, lng);
  return placeLabel(await nominatim('reverse', { lat, lon: lng, zoom: 16, addressdetails: 1 }));
}

const UK_VIEW = { lat: 54.2, lng: -2.6, zoom: 5 };

async function mountMap(inv, mapEl, input, pin) {
  let L;
  try { L = await loadLeaflet(); } catch (e) { return; }      // offline: keep the plain text box
  mapEl.hidden = false;
  mapEl.closest('.map-wrap')?.classList.add('has-map');
  const map = L.map(mapEl, { scrollWheelZoom: false }).setView([UK_VIEW.lat, UK_VIEW.lng], UK_VIEW.zoom);
  L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
    maxZoom: 19, attribution: '© <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap</a> contributors',
  }).addTo(map);
  let marker = null, revTimer = null;
  const place = (lat, lng, zoom) => {
    pin.lat = Math.round(lat * 1e6) / 1e6; pin.lng = Math.round(lng * 1e6) / 1e6;
    if (!marker) {
      marker = L.marker([lat, lng], { draggable: true, autoPan: true }).addTo(map);
      marker.on('dragend', () => { const p = marker.getLatLng(); place(p.lat, p.lng); lookup(); });
    } else marker.setLatLng([lat, lng]);
    if (zoom) map.setView([lat, lng], zoom);
  };
  const lookup = () => {      // debounced: the label follows the pin at most once a second
    clearTimeout(revTimer);
    revTimer = setTimeout(async () => {
      const at = [pin.lat, pin.lng];
      try { const lbl = await reverseGeocode(at[0], at[1]); if (lbl && pin.lat === at[0] && pin.lng === at[1]) input.value = lbl; } catch (e) { /* keep the text */ }
    }, 1000);
  };
  map.on('click', (e) => { place(e.latlng.lat, e.latlng.lng); lookup(); });
  const find = async (text, zoom) => {
    if (!text) return false;
    try { const g = await geocode(text, inv); if (g) { place(g.lat, g.lng, zoom); return true; } } catch (e) { /* fall through */ }
    return false;
  };
  input.addEventListener('keydown', async (e) => {
    if (e.key !== 'Enter') return;
    e.preventDefault();
    if (!(await find(input.value.trim(), 14))) toast('Couldn’t find that place. Try dropping a pin.');
  });
  setTimeout(() => map.invalidateSize(), 300);
  if (!(await find(inv.default, 13))) {
    const c = Array.isArray(inv.center) ? { lat: inv.center[0], lng: inv.center[1] } : inv;
    if (c && Number.isFinite(Number(c.lat)) && Number.isFinite(Number(c.lng))) place(Number(c.lat), Number(c.lng), 12);
  }
}

// ---------------------------------------------------------------- screen 3: survey
// A question whose picks are things to rule out (deal-breakers) reads as "no …"; its likes read as "love …".
const lowerFirst = (t) => (/^[A-Z][a-z]/.test(t) ? t[0].toLowerCase() + t.slice(1) : t);
// A short phrase for an answer, for the reply line and the brief sentence. Domain-free: it reads only the value's shape.
function phraseOf(inv, v) {
  const unit = (['null','none','undefined','n/a','-'].includes(String(inv.unit ?? '').trim().toLowerCase()) ? '' : (inv.unit || ''));
  const clip = (s) => { s = String(s).trim(); return s.length > 48 ? s.slice(0, 46).trimEnd() + '…' : s; };
  if (v == null || v === '') return '';
  if (typeof v === 'number') return fmtNum(v, unit);
  if (typeof v === 'string') return clip(v);
  if (Array.isArray(v)) {
    if (!v.length) return '';
    if (inv.widget === 'rank') return `${v[0]} first`;
    if (isRuleOut(inv)) return clip('no ' + v.slice(0, 3).map(lowerFirst).join(', no ') + (v.length > 3 ? '…' : ''));
    return clip(v.slice(0, 3).join(', ') + (v.length > 3 ? '…' : ''));
  }
  if (typeof v === 'object') {
    if (v.label) return clip(v.label);
    if (v.place) return clip(typeof v.place === 'object' ? v.place.label || '' : v.place);
    if ('min' in v && 'max' in v) return inv.widget === 'slider' ? `about ${fmtNum((v.min + v.max) / 2, unit)}` : `${fmtNum(v.min, unit)} to ${fmtNum(v.max, unit)}`;
    if ('comfort' in v) return `${fmtNum(v.comfort, unit)}${v.stretch != null && v.stretch !== v.comfort ? `, up to ${fmtNum(v.stretch, unit)} at a stretch` : ''}`;
    if ('choice' in v && !('lean' in v)) {     // a when-answer: the chip, and the date when they picked one
      const day = v.date && !Number.isNaN(Date.parse(v.date)) ? new Date(v.date).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' }) : '';
      const pick = v.choice && v.choice !== 'By a date' ? lowerFirst(String(v.choice)) : '';
      return clip(pick && day ? `${pick}, by ${day}` : day ? `by ${day}` : pick);
    }
    if (inv.widget === 'tradeoff' && 'lean' in v) return clip(lowerFirst(leanWords(v.left, v.right, v.lean)));
    if (inv.widget === 'flex') {
      const of = (k) => Object.keys(v).filter((o) => v[o] === k).map(lowerFirst);
      const bits = of('fixed').map((o) => o + ' fixed').concat(of('flexible').map((o) => o + ' can bend'));
      return bits.length ? clip(bits.slice(0, 3).join(', ') + (bits.length > 3 ? '…' : '')) : '';
    }
    if (isRuleOut(inv)) {
      const of = (k) => Object.keys(v).filter((o) => v[o] === k).map(lowerFirst);
      const bits = [...of('must'), ...of('nice')].map((o) => 'love ' + o).concat(of('no').map((o) => 'no ' + o));
      return bits.length ? clip(bits.slice(0, 3).join(', ') + (bits.length > 3 ? '…' : '')) : '';
    }
    const keen = Object.entries(v).filter(([, x]) => x === true || x === 'must' || x === 'yes').map(([k]) => k);
    return keen.length ? clip(keen.slice(0, 3).join(', ')) : '';
  }
  return '';
}

const SINGLE_PICK = new Set(['this_or_that', 'choice']);

// The brief sentence along the bottom: grows a phrase per answer during the questions, then carries the
// played-back headline through the run and the shortlist.
const $brief = h('div', { class: 'brief-bar', hidden: true });
document.body.append($brief);
let surveyJump = null;           // the questions screen's "go to this answer", while it is up
const briefPhrases = new Map();   // invitation id -> phrase, in question order
let briefOrder = [];
let briefNew = null;
function syncBrief(key) {
  const k = key || state.screen;
  let label = null, kids = [];
  if (k === 'survey') {
    const ps = briefOrder.filter((id) => briefPhrases.get(id));
    if (ps.length) {
      label = 'So far';
      ps.forEach((id, i) => {
        if (i) kids.push(', ');
        kids.push(h('button', { type: 'button', class: 'brief-phrase' + (id === briefNew ? ' new' : ''), title: 'Change this answer',
          onclick: () => surveyJump && surveyJump(id) }, briefPhrases.get(id)));
      });
    }
  } else if (inRun(k) && state.playback && state.playback.headline) {
    label = 'Your brief';
    kids = [state.playback.headline];
  }
  $brief.hidden = !label;
  document.body.classList.toggle('has-brief', !!label);
  if (label) {
    $brief.replaceChildren(h('div', { class: 'brief-inner' }, h('span', { class: 'brief-label' }, label), h('p', { class: 'brief-text' }, kids)));
    document.body.style.setProperty('--brief-h', `${$brief.offsetHeight}px`);   // the survey's Next row sits just above it
  }
}

function screenSurvey(survey) {
  const qsList = survey.questions || [];
  if (!qsList.length) return skipSurvey();
  const widgets = qsList.map((inv) => ({ inv, ...buildWidget(inv) }));
  // A question about earlier answers (fixed or flexible) reads them live from the other cards.
  widgetCtx.peek = (dim) => { const w = widgets.find((x) => x.inv.dimension === dim); return w ? phraseOf(w.inv, w.getValue()) : ''; };
  briefPhrases.clear(); briefNew = null;
  briefOrder = qsList.map((inv) => inv.id);
  const total = widgets.length;
  let at = 0;
  let advanceT = null;

  const cards = widgets.map((w, i) => {
    const { inv, body } = w;
    const card = h('article', { class: 'qcard', 'data-id': inv.id, hidden: i !== 0 },
      h('div', { class: 'qmain' },
        inv.remembered && h('span', { class: 'remembered-tag', title: unmask(inv.remembered) }, 'Remembered'),
        h('h2', {}, inv.prompt),
        inv.widget === 'slider'
          ? h('p', { class: 'why' }, h('b', {}, 'Not sure exactly? '), 'Double-click the handle to make it fuzzy.')
          : inv.why && h('p', { class: 'why' }, h('b', {}, 'Why we ask: '), inv.why),
        h('div', { class: 'widget' }, body)));
    w.card = card;
    // Any touch on the widget counts as an answer: reply, grow the brief, and move on for a single pick.
    w.refresh = () => {
      const phrase = phraseOf(inv, w.getValue());
      if (!phrase) return false;
      card.classList.add('answered');
      if (briefPhrases.get(inv.id) !== phrase) { briefPhrases.set(inv.id, phrase); briefNew = inv.id; }
      syncBrief('survey');
      if (w === widgets[at]) syncNext();
      return true;
    };
    const touched = (e) => setTimeout(() => {
      if (!w.refresh()) return;
      if (SINGLE_PICK.has(inv.widget) && e.type === 'click' && e.target.closest('button') && i === at && i < total - 1) {
        clearTimeout(advanceT);
        advanceT = setTimeout(() => { if (at === i) go(i + 1); }, 900);
      }
    }, 0);
    ['click', 'dblclick', 'input', 'change', 'keyup', 'pointerup'].forEach((t) => body.addEventListener(t, touched));
    return card;
  });

  const missingPick = (w) => SINGLE_PICK.has(w.inv.widget) && (w.getValue() == null || w.getValue() === '');
  // An either/or question has no sensible default: Next looks off until a card is picked, and says why if pressed.
  const waitingPick = (w) => w.inv.widget === 'this_or_that' && missingPick(w);
  const pickHint = h('span', { class: 'pick-hint', role: 'status', 'aria-live': 'polite' });
  let hintT = null;
  const syncNext = () => {
    const wait = waitingPick(widgets[at]);
    nextBtn.classList.toggle('waiting', wait);
    nextBtn.setAttribute('aria-disabled', String(wait));
    if (!wait) { pickHint.textContent = ''; clearTimeout(hintT); }
  };
  const flagMissing = (w) => {
    w.card.classList.add('missing');
    setTimeout(() => w.card.classList.remove('missing'), 1600);
    if (w.inv.widget === 'this_or_that') {
      pickHint.textContent = 'Pick one to go on';
      clearTimeout(hintT); hintT = setTimeout(() => { pickHint.textContent = ''; }, 2600);
      return;
    }
    toast('Pick one to carry on.');
  };
  const backBtn = h('button', { class: 'link-btn', type: 'button', onclick: () => go(at - 1) }, '← Back');
  const count = h('span', { class: 'q-count' });
  const nextBtn = h('button', { class: 'btn lg', type: 'button', 'data-redo': 'Play it back', onclick: () => next() }, 'Next');
  const head = h('div', { class: 'survey-head' },
    h('h1', {}, 'A few questions first'),
    survey.intro && h('p', { class: 'survey-intro' }, survey.intro));

  const go = (i) => {
    clearTimeout(advanceT);
    if (i < 0 || i >= total) return;
    // Some answers settle a moment after the tap (a place name looked up for a pin): read the one we leave again.
    if (widgets[at].card.classList.contains('answered')) widgets[at].refresh();
    at = i;
    cards.forEach((c, j) => { c.hidden = j !== i; });
    if (widgets[i].onShow) widgets[i].onShow();
    backBtn.style.visibility = i === 0 ? 'hidden' : 'visible';
    count.textContent = qCount(i, total);
    mascot.hop();
    nextBtn.textContent = i === total - 1 ? 'Play it back' : 'Next';
    syncNext();
    cards[i].classList.remove('enter'); void cards[i].offsetWidth; cards[i].classList.add('enter');
    window.dispatchEvent(new Event('resize'));   // a map in a card that was hidden measures itself again
    window.scrollTo({ top: 0 });
  };
  const next = () => {
    if (missingPick(widgets[at])) { flagMissing(widgets[at]); return; }
    if (at < total - 1) go(at + 1); else submit();
  };
  const submit = async () => {
    const answers = [];
    for (const [i, w] of widgets.entries()) {
      if (missingPick(w)) { go(i); flagMissing(w); return; }
      answers.push({ invitation_id: w.inv.id, dimension: w.inv.dimension, value: w.getValue(), ...(w.getExtra ? w.getExtra() : {}) });
    }
    nextBtn.disabled = true;
    nextBtn.textContent = 'Putting it into words…';
    const t0 = Date.now();
    show(h('section', { class: 'screen words' }, h('h1', { class: 'sr-only' }, 'Putting it into words'),
      h('div', { class: 'words-stage' }, h('div', { class: 'words-box', role: 'status' }, h('span', {}, 'Putting it into words…')))), 'brief');
    mascot.focus(briefOrder.map((id) => briefPhrases.get(id)).filter(Boolean));   // what you said gathers round it while it writes
    try {
      const pb = await api('POST', `/api/session/${state.session}/answers`, { answers });
      await new Promise((r) => setTimeout(r, Math.max(0, (FAST ? 600 : 2200) - (Date.now() - t0))));   // let the moment land
      goPlayback(pb && pb.headline ? pb : null);
    } catch (e) {
      toast('Hmm, that did not save. Try again.'); nextBtn.disabled = false; nextBtn.textContent = 'Play it back';
      show(el, 'survey', true);
    }
  };

  const mascotSlot = h('div', { class: 'q-mascot', 'aria-hidden': 'true' });
  const el = h('section', { class: 'screen survey' },
    mascotSlot,
    h('div', { class: 'survey-main' },
      head,
      saidRow(survey.given),
      cards,
      h('div', { class: 'survey-foot' }, backBtn, count, h('span', { class: 'next-wrap' }, pickHint, nextBtn))));

  // Keys: A, B, C pick an option on a single-pick question; Enter moves on. Neither fires while typing.
  surveyKeys = (e) => {
    if (e.metaKey || e.ctrlKey || e.altKey) return;
    const t = e.target;
    if (/^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName) || t.isContentEditable) return;
    const w = widgets[at];
    if (SINGLE_PICK.has(w.inv.widget) && /^[a-z]$/i.test(e.key)) {
      const b = [...w.card.querySelectorAll('.tot-card, .choice')][e.key.toLowerCase().charCodeAt(0) - 97];
      if (b) { e.preventDefault(); b.click(); }
    } else if (e.key === 'Enter' && t.tagName !== 'BUTTON') {
      e.preventDefault(); next();
    }
  };
  surveyJump = (id) => { const i = widgets.findIndex((w) => w.inv.id === id); if (i >= 0) { go(i); widgets[i].card.querySelector('button, input, textarea, [tabindex]')?.focus({ preventScroll: true }); } };
  el.mascotSlot = mascotSlot;
  go(0);
  show(el, 'survey');
}
// What the goal already settled: shown above a short survey, so the questions left read as the last few.
function saidRow(lines) {
  const items = (lines || []).filter(Boolean);
  if (!items.length) return null;
  return h('div', { class: 'survey-given', 'data-slot': 'given' }, h('span', { class: 'given-label' }, 'You said'),
    h('ul', { class: 'given-chips' }, items.map((t) => h('li', {}, unmask(t)))));
}
// "2 of 3"; a single question needs no counter.
function qCount(i, total) {
  return total <= 1 ? 'Just this one' : `${i + 1} of ${total}`;
}
// Nothing worth asking: straight to the brief, which still plays the goal back so any line can be fixed before Go.
async function skipSurvey() {
  show(h('section', { class: 'screen words' }, h('h1', { class: 'sr-only' }, 'Putting it into words'),
    h('div', { class: 'words-stage' }, h('div', { class: 'words-box', role: 'status' }, h('span', {}, 'Putting it into words…')))), 'brief');
  try {
    const pb = await api('POST', `/api/session/${state.session}/answers`, { answers: [] });
    goPlayback(pb && pb.headline ? pb : null);
  } catch (e) { goPlayback(null); }
}
let surveyKeys = null;
document.addEventListener('keydown', (e) => { if (state.screen === 'survey' && surveyKeys) surveyKeys(e); });

// ---------------------------------------------------------------- screen 4: brief
const PB_FIELDS = [
  ['priorities', 'What matters most', true],
  ['deal_breakers', 'Deal-breakers', false],
  ['trade_offs', "What you'd trade", false],
  ['may_do_alone', 'I’ll do these myself', false],
  ['must_ask_first', 'I’ll ask you first', false],
];

async function goPlayback(given) {
  let pb = given;
  if (!pb) {
    $app.replaceChildren(h('div', { class: 'loading' }, h('div', { class: 'spinner' }), 'Putting it into words…'));
    setDots('brief');
    try { pb = await api('GET', `/api/session/${state.session}/playback`); } catch (e) { toast('Could not load the summary.'); return; }
  }
  state.playback = pb;
  // The brief, pared down: the headline, then the mascot with what matters and the hard nos on its left
  // and where it will look first on its right. Every line can still be changed by clicking it.
  // Each line: click the words to change them, × (on hover) to remove it; priorities can be dragged into a new order.
  const editable = (t, cls = '') => {
    const txt = h('span', { class: 'pb-txt', contenteditable: 'true', spellcheck: 'false' }, t);
    const li = h('li', { 'data-orig': t, class: cls }, txt,
      h('button', { type: 'button', class: 'pb-x', title: 'Remove', 'aria-label': `Remove ${t}`, onclick: () => li.remove() }, '×'));
    txt.addEventListener('input', () => li.classList.toggle('edited', txt.textContent.trim() !== li.dataset.orig));
    txt.addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); txt.blur(); } });
    return li;
  };
  const listOf = (tag, cls, field, items, sortable) => {
    const list = h(tag, { class: cls, 'data-field': field, 'data-orig-list': JSON.stringify(items) }, items.map((t) => editable(t)));
    if (sortable) {
      let dragging = null;
      list.querySelectorAll('li').forEach((li) => {
        li.draggable = true; li.classList.add('sortable');
        li.addEventListener('dragstart', (e) => { dragging = li; li.classList.add('dragging'); e.dataTransfer.effectAllowed = 'move'; e.dataTransfer.setData('text/plain', ''); });
        li.addEventListener('dragend', () => { li.classList.remove('dragging'); dragging = null; });
        li.addEventListener('dragover', (e) => {
          e.preventDefault();
          if (!dragging || dragging === li) return;
          const r = li.getBoundingClientRect();
          list.insertBefore(dragging, e.clientY < r.top + r.height / 2 ? li : li.nextSibling);
        });
      });
    }
    return list;
  };
  const prios = (pb.priorities || []).filter(Boolean);
  const nos = (pb.deal_breakers || []).filter(Boolean);
  const loves = (pb.nice_to_haves || []).filter(Boolean);
  const trades = (pb.trade_offs || []).filter(Boolean);
  const f = pb.focus && Array.isArray(pb.focus.items) && pb.focus.items.length ? pb.focus : null;
  // Left: the details (what matters, where we'll look first). Right: what they'd love and the hard nos, when there are any.
  const said = (pb.given || []).filter(Boolean);   // what the goal already settled: never asked, played back
  const left = h('div', { class: 'pb-side left' },
    said.length > 0 && h('div', { class: 'pb-group', 'data-slot': 'given' }, h('h2', {}, 'You said'),
      listOf('ul', 'pb-given', 'given', said, false)),
    prios.length > 0 && h('div', { class: 'pb-group' }, h('h2', {}, 'What matters most'),
      listOf('ol', 'pb-prios', 'priorities', prios, true)),
    trades.length > 0 && h('div', { class: 'pb-group' }, h('h2', {}, 'What you’d trade'),
      listOf('ul', 'pb-trades', 'trade_offs', trades, false)),
    f && h('div', { class: 'pb-group' }, h('h2', {}, f.label || 'Where we’ll look first'),
      listOf('ul', 'pb-areas', f.field || 'focus', f.items, false)));
  const right = h('div', { class: 'pb-side right' },
    loves.length > 0 && h('div', { class: 'pb-group' }, h('h2', {}, 'You’d love'),
      listOf('ul', 'pb-loves', 'nice_to_haves', loves, false)),
    nos.length > 0 && h('div', { class: 'pb-group' }, h('h2', {}, 'Hard nos'),
      listOf('ul', 'pb-nos', 'deal_breakers', nos, false)));
  const perch = h('div', { class: 'pb-perch', 'aria-hidden': 'true' });

  const goBtn = h('button', { class: 'btn lg', 'data-redo': 'Go', onclick: () => { goBtn.disabled = true; sendGo(); } }, 'Go');
  const el = h('section', { class: 'screen playback' },
    h('div', { class: 'pb-head' }, h('h1', {}, pb.headline),
      state.voice && pb.headline && speakButton(() => pb.headline, { toast, speak: MOCK ? (t) => mock.speak(t) : undefined })),
    h('div', { class: 'pb-orbit' }, left, perch, right),
    rememberedLines(pb.remembered),
    h('div', { class: 'pb-foot' },
      h('span', { class: 'note' }, 'Not quite right? Click any line to change it.'),
      goBtn));
  goBtn.classList.add('xl');
  show(el, 'brief');
  mascot.perch(perch, 1.7);
}

function focusLine(f) {
  if (!f || !Array.isArray(f.items) || !f.items.length) return null;
  const list = h('ul', { class: 'focus-items', 'data-field': f.field || 'focus' }, f.items.map((t) => {
    const li = h('li', { contenteditable: 'true', spellcheck: 'false', 'data-orig': t }, t);
    li.addEventListener('input', () => li.classList.toggle('edited', li.textContent.trim() !== li.dataset.orig));
    li.addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); li.blur(); } });
    return li;
  }));
  return h('div', { class: 'pb-focus' },
    h('div', { class: 'focus-line' }, h('span', { class: 'focus-label' }, (f.label || 'Focus') + ':'), list),
    f.why && h('p', { class: 'focus-why' }, f.why));
}

// Lines memory brought back; each can be removed. Kept lines go back on Go as edits.remembered.
function rememberedLines(lines) {
  if (!Array.isArray(lines) || !lines.length) return null;
  const list = h('ul', { class: 'remembered-lines' }, lines.map((t) => {
    const shown = unmask(t).replace(/^remembered from last time:\s*/i, '');   // the heading already says it
    const li = h('li', { 'data-line': t }, h('span', {}, shown.charAt(0).toUpperCase() + shown.slice(1)),
      h('button', { class: 'rm-remove', title: 'Don’t use this', 'aria-label': 'Remove', onclick: () => {
        li.classList.toggle('removed');
        li.querySelector('.rm-remove').textContent = li.classList.contains('removed') ? 'Undo' : '×';
      } }, '×'));
    return li;
  }));
  return h('div', { class: 'pb-remembered', 'data-slot': 'remembered' },
    h('h3', {}, h('i'), 'Remembered from last time'), list,
    h('p', { class: 'memory-note' }, 'Remove anything that’s no longer true; it won’t be used.'));
}

function collectEdits() {
  const edits = {};
  const textOf = (li) => (li.querySelector('[contenteditable]') || li).textContent.trim();
  document.querySelectorAll('[data-field]').forEach((list) => {
    const key = list.dataset.field;
    const lis = [...list.querySelectorAll('li')];
    let changed = lis.some((li) => !li.classList.contains('empty') && textOf(li) !== li.dataset.orig);
    // a line removed, or the order changed, is an edit too
    if (list.dataset.origList) changed = changed || JSON.stringify(lis.map((li) => li.dataset.orig)) !== list.dataset.origList;
    if (changed) edits[key] = lis.filter((li) => !li.classList.contains('empty')).map(textOf).filter(Boolean);
  });
  return edits;
}

async function sendGo() {
  const edits = collectEdits();
  const rem = document.querySelector('.remembered-lines');
  if (rem) edits.remembered = [...rem.querySelectorAll('li:not(.removed)')].map((li) => li.dataset.line);
  try {
    const goBody = Object.keys(edits).length ? { edits } : {};
    if (RESEARCH_MODE === 'replay') Object.assign(goBody, { mode: 'replay', speed: SPEED });
    const r = await api('POST', `/api/session/${state.session}/go`, goBody);
    startRunView(r.run, false);
  } catch (e) { toast('Could not start the agents.'); }
}

// ---------------------------------------------------------------- screen 4/5: run + results
let stopStream = null;
let timerInt = null;

function startRunView(runId, isReplay) {
  if (stopStream) stopStream();
  clearInterval(timerInt);
  const run = {
    id: runId, recorded: !!isReplay, stages: new Map(), agents: new Map(), t0: Date.now(), done: false,
    els: {},
  };
  state.run = run;

  const title = h('h1', {}, (state.pack && state.pack.title) || 'Your agents');
  const sub = h('div', { class: 'sub' }, 'A team of agents is working the sites for you. They’ll only come back if they really need you.');
  const timer = h('span', { class: 'timer' }, '0:00');
  const modePill = h('span', { class: 'pill live', hidden: true }, 'Live');
  document.querySelectorAll('body > .checkpoints.sheet').forEach((c) => c.remove());   // an older run's questions
  document.body.classList.remove('checkin-open');
  const checkpoints = h('div', { class: 'checkpoints', 'data-slot': 'checkins' });
  const stagesEl = h('div', { class: 'stages', 'data-slot': 'stages' });
  const results = h('div', { class: 'results-slot', 'data-slot': 'choices' });
  const actsSlot = h('div', { class: 'acts-slot' });
  const summary = h('div', { class: 'run-summary', 'data-slot': 'summary', hidden: true });
  const toShortlist = h('button', { class: 'btn lg step-next', hidden: true, onclick: () => goStep(run, 'shortlist') }, 'See your shortlist →');
  const toAct = h('button', { class: 'btn lg step-next', hidden: true, onclick: () => goStep(run, 'act') }, 'Next steps →');
  const back = (to, label) => h('button', { class: 'step-back', onclick: () => goStep(run, to) }, '← ' + label);
  // Beside the agents: the mascot, and under it what it is concluding as the work goes on.
  const mascotSlot = h('div', { class: 'run-mascot', 'aria-hidden': 'true' });
  const thoughtList = h('ol', { class: 'think-list' });
  const decided = h('ul', { class: 'think-decided', 'aria-label': 'Your answers' });   // check-in answers stay pinned on top
  const thinkFeed = h('div', { class: 'think-feed', role: 'log', 'aria-live': 'polite', 'aria-label': 'What Gist is thinking', hidden: true },
    h('div', { class: 'eyebrow' }, 'Thinking out loud'), decided, thoughtList);
  const steps = {
    agents: h('section', { class: 'step agents-step', 'data-screen': 'agents' },
      h('aside', { class: 'run-think' }, mascotSlot, checkpoints, thinkFeed),
      h('div', { class: 'agents-main' },
        h('div', { class: 'run-head' },
          h('div', {}, h('div', { class: 'eyebrow' }, 'Agents at work'), title, sub),
          h('div', { class: 'run-meta' }, modePill)),   // privacy, live and timer held back for now
        summary, stagesEl, h('div', { class: 'step-foot' }, toShortlist))),
    shortlist: h('section', { class: 'step', 'data-screen': 'shortlist', hidden: true },
      back('agents', 'Agents at work'), results, h('div', { class: 'step-foot' }, toAct)),
    act: h('section', { class: 'step', 'data-screen': 'act', hidden: true },
      back('shortlist', 'Your shortlist'), actsSlot),
  };
  run.els = { title, sub, timer, modePill, checkpoints, stagesEl, results, actsSlot, summary, toShortlist, toAct, steps, thinkFeed, thoughtList, decided };
  run.step = 'agents';

  const el = h('section', { class: 'screen' }, steps.agents, steps.shortlist, steps.act);
  el.mascotSlot = mascotSlot;
  run.el = el;
  show(el, 'run');

  timerInt = setInterval(() => {
    const s = Math.floor((Date.now() - run.t0) / 1000);
    timer.textContent = `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;
  }, 500);

  // Wait for the screen swap before applying events.
  setTimeout(() => { stopStream = streamRun(runId, (ev) => { onEvent(run, ev); narrate(run, ev); }); }, 260);
}

// One job per screen: show a single step of the run view.
function goStep(run, name) {
  if (!run.els.steps || !run.els.steps[name]) return;
  run.step = name;
  run.userMoved = true;
  Object.entries(run.els.steps).forEach(([k, el]) => { el.hidden = k !== name; });
  if (visited.run !== run.el) return;   // an older run, no longer on the path
  if (name !== 'agents') visited.results = run.el;
  if (!inRun(state.screen)) return;     // the user is looking at an earlier step
  state.screen = name === 'agents' ? 'run' : 'results';
  setDots(state.screen);
  if (name === 'agents') mascot.perch(run.el.mascotSlot, 1.3, { aura: true }); else mascot.hide();   // the mascot keeps the agents company, not the shortlist
  window.scrollTo({ top: 0, behavior: 'smooth' });
}

// After the run: fold the tile grid into one line and offer the shortlist.
function rememberPhotos(run, data, agentUrl) {
  const fs = data && Array.isArray(data.findings) ? data.findings : [];
  run.photos = run.photos || new Map();
  run.pageShots = run.pageShots || new Map();
  fs.forEach((f) => {
    const ph = f && (f.photo || (f.facts && f.facts.photo)); if (ph && f.url) run.photos.set(f.url, ph);
    // a screenshot counts as this finding's picture only if the agent was sent to that very page
    if (f && f.url && sameUrl(f.url, agentUrl) && Array.isArray(f.shots) && f.shots.length) run.pageShots.set(f.url, f.shots[f.shots.length - 1]);
  });
}

function finishAgents(run, stats) {
  const s = stats || {};
  const n = (v, one, many) => (v == null ? null : `${v} ${v === 1 ? one : many}`);
  const parts = [n(s.agents ?? run.agents.size, 'agent', 'agents'), n(s.sites, 'site', 'sites'), n(s.steps, 'step', 'steps')].filter(Boolean);
  run.els.summary.replaceChildren(h('span', { class: 'summary-text' }, parts.join(' · ')), run.els.toShortlist);
  run.els.summary.hidden = false;
  run.els.stagesEl.classList.add('finished');
  offerShortlist(run);
}

function offerShortlist(run) {
  if (!run.done || !run.hasResults) return;
  run.els.toShortlist.hidden = false;
  if (visited.run === run.el) { visited.results = run.el; if (inRun(state.screen)) setDots(state.screen); }
  if (!run.autoTimer) run.autoTimer = setTimeout(() => { if (!run.userMoved && run.step === 'agents') { goStep(run, 'shortlist'); run.userMoved = false; } }, 2500);
}

function markRecorded(run) {
  run.recorded = true;
  if (run.recordedShown) return;
  run.recordedShown = true;
  run.els.modePill.className = 'pill recorded';
  run.els.modePill.textContent = 'Recorded earlier today';
  run.els.modePill.hidden = false;
}

function ensureStage(run, name) {
  if (run.stages.has(name)) return run.stages.get(name);
  const idx = run.stages.size + 1;
  const tiles = h('div', { class: 'tiles' });
  const count = h('span', { class: 'stage-count' });
  const el = h('div', { class: 'stage pending', 'data-state': 'pending', 'data-stage': name },
    h('div', { class: 'stage-head' },
      h('span', { class: 'stage-num' }, idx), h('span', { class: 'stage-name' }, humanKey(name)),
      h('span', { class: 'stage-line' }), count),
    tiles);
  run.els.stagesEl.append(el);
  const st = { name, el, tiles, count, sources: [] };
  run.stages.set(name, st);
  return st;
}

function ensureAgent(run, source, info = {}) {
  if (run.agents.has(source)) return run.agents.get(source);
  const st = ensureStage(run, info.stage || 'other');
  const pill = h('span', { class: 'pill queued', 'data-state': 'queued' }, 'queued');
  const stepEl = h('div', { class: 'tile-step' }, 'Waiting for its turn');
  const steps = h('span', {}, '0 steps');
  const link = h('span', {});
  let host = '';
  try { host = info.url && !info.url.includes('{') ? new URL(info.url).hostname.replace(/^www\./, '') : ''; } catch (e) { /* ignore */ }
  const lensEl = h('div', { class: 'tile-lens' }, tileTitle(info, source));
  const shotEl = h('div', { class: 'tile-shot', 'data-slot': 'shot', hidden: true });
  const tagEl = h('span', { class: 'tag-indicative', title: ESTIMATE_TIP, hidden: !info.indicative }, 'estimate');
  const el = h('div', { class: 'tile queued', 'data-state': 'queued', 'data-source': source, 'data-indicative': info.indicative ? '1' : null },
    h('div', { class: 'tile-top' }, lensEl, tagEl, pill),
    h('div', { class: 'tile-site', title: info.name || '' }, info.name || host || source),
    shotEl,
    stepEl,
    h('div', { class: 'tile-foot' }, steps, link));
  st.tiles.append(el);
  st.sources.push(source);
  const a = { source, info, st, el, pill, stepEl, steps, link, lensEl, shotEl, tagEl, n: 0, status: 'queued' };
  run.agents.set(source, a);
  updateStageCount(st, run);
  return a;
}

function tileTitle(info, source) {
  return [info.lens || humanKey(source), info.candidate].filter(Boolean).join(' · ');
}

function shotSrc(u) { return u.startsWith('data:image/') ? u : `/api/shot?u=${encodeURIComponent(u)}`; }

// Latest screenshot URL carried by an event: `shot`, `screenshot`, last of `shots`, or the findings' shots.
function shotOf(d) {
  if (!d) return null;
  if (typeof d.shot === 'string') return d.shot;
  if (typeof d.screenshot === 'string') return d.screenshot;
  if (Array.isArray(d.shots) && d.shots.length) return d.shots[d.shots.length - 1];
  const fs = d.data && Array.isArray(d.data.findings) ? d.data.findings : [];
  for (const f of fs) if (f && Array.isArray(f.shots) && f.shots.length) return f.shots[f.shots.length - 1];
  return null;
}

function setShot(a, u) {
  if (!u || a.shotUrl === u) return;
  a.shotUrl = u;
  a.shotEl.hidden = false;
  a.shotEl.replaceChildren(h('img', { src: shotSrc(u), alt: 'Latest screen', loading: 'lazy' }));
}

function setStatus(run, a, status) {
  a.status = status;
  a.el.className = 'tile ' + status;
  a.el.dataset.state = status;
  a.pill.dataset.state = status;
  a.pill.className = 'pill ' + status;
  a.pill.textContent = status;
  updateStageCount(a.st, run);
}

function updateStageCount(st, run) {
  const ags = st.sources.map((s) => run.agents.get(s)).filter(Boolean);
  const done = ags.filter((a) => ['done', 'error', 'skipped'].includes(a.status)).length;
  st.count.textContent = `${done} of ${ags.length} done`;
  if (ags.length && done === ags.length) { st.el.classList.remove('active', 'pending'); st.el.classList.add('complete'); st.el.dataset.state = 'complete'; }
}

function activateStage(run, name) {
  const st = ensureStage(run, name);
  st.el.classList.remove('pending');
  if (!st.el.classList.contains('complete')) { st.el.classList.add('active'); st.el.dataset.state = 'active'; }
}

// Sources outside the plan (e.g. the coordinator's check-ins) get no tile.
function agentFor(run, source) {
  if (run.agents.has(source)) return run.agents.get(source);
  return run.planned ? null : ensureAgent(run, source);
}

function onEvent(run, ev) {
  const d = ev.data || {};
  switch (ev.type) {
    case 'run.started': {
      if (d.recorded) markRecorded(run);
      if ((d.plan || []).length) run.planned = true;
      (d.plan || []).forEach((p) => ensureAgent(run, p.source, p));
      break;
    }
    case 'stage.started':
      if (run.recorded) cpAll(run, '.checkpoint[data-state=open]').forEach((c) => answerCheckpoint(run, c.dataset.source, null));
      activateStage(run, d.stage); break;
    case 'agent.started': {
      if (run.acts && run.acts.has(d.source)) {
        actStep(run, d.source, 'Agent started');
        const c = run.acts.get(d.source);           // a link to the agent's own live session on H Company (it opens there, not here)
        if (d.view_url && c.kind !== 'calendar' && /^https:\/\//.test(d.view_url) && !c.card.querySelector('.ac-live')) {
          c.card.querySelector('.act-top').append(h('a', { class: 'ac-live', href: d.view_url, target: '_blank', rel: 'noopener' }, 'Watch live on H Company ↗'));
          const empty = c.shotBox && c.shotBox.querySelector('.ac-shot-empty');
          if (empty) empty.replaceChildren(h('a', { href: d.view_url, target: '_blank', rel: 'noopener' }, 'Watch the agent fill it in live ↗'));
        }
        break;
      }
      const a = agentFor(run, d.source);
      if (!a) { if ('agent.started' === 'agent.answer' || 'agent.started' === 'agent.error') clearCheckpoint(run, d.source); break; }
      activateStage(run, a.st.name);
      if (d.url) a.startUrl = d.url;
      setStatus(run, a, 'working');
      if (d.candidate || d.indicative) {
        if (d.candidate) a.info.candidate = d.candidate;
        if (d.indicative) { a.info.indicative = true; a.tagEl.hidden = false; a.el.dataset.indicative = '1'; }
        a.lensEl.textContent = tileTitle(a.info, a.source);
      }
      a.stepEl.textContent = 'Opening the site…';
      setShot(a, shotOf(d));
      if (d.view_url && !(PRIVACY && run.acts && run.acts.has(d.source))) a.link.replaceChildren(h('a', { href: d.view_url, target: '_blank', rel: 'noopener' }, 'watch live'));
      break;
    }
    case 'agent.step': {
      const ans = /^(?:You answered|No answer, going with): (.*)$/.exec(d.text || '');
      if (ans) answerCheckpoint(run, d.source, ans[1]);
      else if (run.recorded) answerCheckpoint(run, d.source, null);
      if (run.acts && run.acts.has(d.source)) { actStep(run, d.source, d.text); break; }
      const a = agentFor(run, d.source);
      if (!a) { if ('agent.step' === 'agent.answer' || 'agent.step' === 'agent.error') clearCheckpoint(run, d.source); break; }
      if (a.status === 'queued') setStatus(run, a, 'working');
      a.n += 1;
      a.steps.textContent = `${a.n} step${a.n === 1 ? '' : 's'}`;
      a.stepEl.textContent = d.text || '';
      setShot(a, shotOf(d));
      a.stepEl.classList.remove('flash'); void a.stepEl.offsetWidth; a.stepEl.classList.add('flash');
      break;
    }
    case 'agent.ask': {
      if (run.acts && run.acts.has(d.source)) {
        const c = run.acts.get(d.source);
        actStep(run, d.source, 'Waiting for you: ' + (d.question || ''));
        showCheckpoint(run, { source: d.source, info: { lens: c.title || d.source }, status: 'asking' }, d);
        break;
      }
      const a = agentFor(run, d.source);
      if (!a) { showCheckpoint(run, { source: d.source, info: { lens: humanKey(d.source) }, status: 'asking' }, d); break; }
      setStatus(run, a, 'asking');
      a.stepEl.textContent = 'Waiting for you: ' + (d.question || '');
      showCheckpoint(run, a, d);
      break;
    }
    case 'agent.answer': {
      const a = agentFor(run, d.source);
      if (!a) { if ('agent.answer' === 'agent.answer' || 'agent.answer' === 'agent.error') clearCheckpoint(run, d.source); break; }
      setStatus(run, a, 'done');
      rememberPhotos(run, d.data, a.startUrl || a.info.url);
      const n = d.data && Array.isArray(d.data.findings) ? d.data.findings.length : null;
      a.stepEl.textContent = n != null ? `Finished, ${n} finding${n === 1 ? '' : 's'}` : 'Finished';
      setShot(a, shotOf(d));
      a.link.replaceChildren();
      clearCheckpoint(run, d.source);
      break;
    }
    case 'agent.error': {
      const a = agentFor(run, d.source);
      if (!a) { if ('agent.error' === 'agent.answer' || 'agent.error' === 'agent.error') clearCheckpoint(run, d.source); break; }
      setStatus(run, a, /\bskipp/i.test(d.error || '') ? 'skipped' : 'error');   // a deliberate skip is not a failure
      a.stepEl.textContent = d.error || 'Something went wrong';
      a.link.replaceChildren();
      clearCheckpoint(run, d.source);
      break;
    }
    case 'synthesis': renderResults(run, d); break;
    case 'act.proposed': run.lastActions = d.actions || []; renderActs(run, d.actions || []); linkPicksToActs(run, d.actions || []); break;
    case 'calendar.slots': actSlots(run, d); break;
    case 'calendar.needs_you': actNeedsYou(run, d); break;
    case 'act.needs_you': actNeedsYou(run, d); break;
    case 'act.approved': actState(run, d.id, 'working'); break;
    case 'act.declined': actState(run, d.id, 'declined'); break;
    case 'act.ready': actReady(run, d); break;
    case 'act.sent': actSent(run, d); break;
    case 'act.done': {
      const c = run.acts && run.acts.get(d.id);
      if (c && d.handoff_url && !c.handoff) checkoutReady(run, c, { id: d.id, kind: 'checkout', handoff_url: d.handoff_url, pay: false });
      actState(run, d.id, 'done'); break;
    }
    case 'act.error': actState(run, d.id, 'error', d.error); break;
    case 'act.closed': { const p = run.els.actsEl && run.els.actsEl.querySelector('[data-slot=act]'); if (p) p.dataset.state = 'closed'; break; }
    case 'run.done': {
      run.done = true;
      clearInterval(timerInt);
      run.stages.forEach((st) => { st.el.classList.remove('active', 'pending'); st.el.classList.add('complete'); st.el.dataset.state = 'complete'; });
      if (!run.recordedShown) { run.els.modePill.className = 'pill done'; run.els.modePill.textContent = 'Finished'; }
      if (!run.hasResults) renderResults(run, { top: [], headline: 'The search stopped before it could make a shortlist. Try again, or try a broader goal.' });
      run.els.sub.textContent = (run.top || []).length ? 'Done. Your shortlist is ready.' : 'Done. Nothing to shortlist this time.';
      finishAgents(run, d.stats || {});
      break;
    }
    default: break;
  }
}

// ---- Thinking out loud: emerging conclusions under the mascot while the agents work ----
// Every line is the agents' own words or their findings, never written here: a step that judges something
// ("this one looks good", "that's a deal-breaker", "I found 12 results") is kept, the clicking and scrolling are not.
const STEP_MECH = /^(clicking|using|choosing|scrolling|opening|going back|typing|waiting|agent started|trying|pressing|navigating|selecting|entering|hovering)\b/i;
const STEP_NOISE = /cookie|captcha|verify you are human|security verification|answer tool|tool needs|search button|dropdown|autocomplete|loading|^(let me|now let me|i'?ll|i'?m on|i'?m back|the option|i can see (the|some)|i need to|i now have (enough|all the details|the information)|i have all the details)\b/i;
const STEP_JUDGE = /\b(good|great|best|better|worse|looks?|seems?|promising|confirmed|found|exclud\w*|deal-?breakers?|none|only|not|too|cheaper|pricier|within|over|under|fits?|match(es|ing)?|rated|results?|options?|now have|have all|reviewed)\b/i;
function stepThought(text) {
  let t = String(text || '').replace(/\s+/g, ' ').trim();
  if (STEP_MECH.test(t)) return '';
  t = t.replace(/^(good|ok(ay)?|great|perfect|now)[,.!]?\s+/i, '');
  // keep the conclusion, not the next click: drop any sentence after it that only says what it will do next
  t = t.replace(/(?<=[.!?:])\s+(let me|now let me|i'?ll|i need to|i will|now i|next)\b.*$/i, '').trim();
  if (t.length < 30 || STEP_NOISE.test(t) || !STEP_JUDGE.test(t)) return '';
  return cap(t.length > 150 ? t.slice(0, 147).trimEnd() + '…' : t);
}
function firstLine(t) {
  const s = String(t || '').split(/\n|(?<=\.)\s/)[0].replace(/^\s*(\d+[.)]|[-•*])\s*/, '').trim();
  return s.length > 120 ? s.slice(0, 117).trimEnd() + '…' : s;
}
function think(run, text, tag, prio = 1) {
  const t = unmask(String(text || '').trim());
  if (!t || !run.els.thoughtList) return;
  run.thinking = run.thinking || { queue: [], seen: new Set(), timer: null };
  const k = t.toLowerCase();
  if (run.thinking.seen.has(k)) return;
  run.thinking.seen.add(k);
  const q = run.thinking.queue;
  q.push({ t, tag, prio });
  // never fall far behind the work: past six waiting, the least important, oldest one goes
  while (q.length > 6) { const lo = Math.min(...q.map((x) => x.prio)); q.splice(q.findIndex((x) => x.prio === lo), 1); }
  if (!run.thinking.timer) sayNext(run);
}
function sayNext(run) {
  const th = run.thinking;
  const next = th.queue.shift();
  if (!next) { th.timer = null; return; }
  const list = run.els.thoughtList;
  run.els.thinkFeed.hidden = false;
  list.prepend(h('li', { class: 'think-item fresh' }, next.tag && h('span', { class: 'think-tag' }, next.tag), h('span', { class: 'think-text' }, next.t)));
  while (list.children.length > 6) list.lastElementChild.remove();
  if (visited.run === run.el && run.step === 'agents') mascot.hop();
  th.timer = setTimeout(() => sayNext(run), FAST || run.done ? 450 : 1800);
}
function narrate(run, ev) {
  const d = ev.data || {};
  const src = d.source;
  if (src && run.acts && run.acts.has(src)) return;            // the act stage handles the person's own details
  const a = src ? run.agents.get(src) : null;
  const tag = a ? tileTitle(a.info || {}, src) : '';
  switch (ev.type) {
    case 'stage.started': if (d.stage) think(run, `On to ${humanKey(d.stage).toLowerCase()}…`, '', 1); break;
    case 'agent.step': {
      if (src === 'gist') {
        const m = /^(?:You answered|No answer, going with): (.*)$/.exec(d.text || '');
        if (m) break;                  // the check-in panel writes its own line when it folds away
        else if (d.text && !/^waiting/i.test(d.text)) think(run, d.text, 'Gist', 2);
        break;
      }
      if (!a) break;
      const t = stepThought(d.text);
      if (!t || Date.now() - (a.thoughtAt || 0) < 5000) break;   // one thought per agent every few seconds
      a.thoughtAt = Date.now();
      think(run, t, tag, 1);
      break;
    }
    case 'agent.ask': if (src !== 'gist') think(run, `I need you: ${d.question || ''}`, tag, 3); break;   // Gist's own: the bubble says it
    case 'agent.answer': {
      const rows = (d.data && Array.isArray(d.data.findings) ? d.data.findings : []).filter((r) => r && typeof r === 'object');
      rows.slice(0, 2).forEach((r) => {
        const subj = String(r.subject || '').trim(), sum = firstLine(r.summary);
        const line = subj && sum && !sum.toLowerCase().startsWith(subj.toLowerCase()) ? `${subj}: ${sum}` : subj || sum;
        if (line) think(run, line, tag, 2);
      });
      break;
    }
    case 'synthesis': {
      const areas = (Array.isArray(d.areas) ? d.areas : []).filter((x) => x && x.name)
        .sort((x, y) => (Number(y.score) || 0) - (Number(x.score) || 0)).slice(0, 3).map((x) => x.name);
      if (areas.length) think(run, `These fit you best: ${areas.join(', ')}`, 'Gist', 3);
      const top = (Array.isArray(d.top) ? d.top : []).map((x) => x && x.title).filter(Boolean).slice(0, 3);
      if (top.length) think(run, `My shortlist: ${top.join(' · ')}`, 'Gist', 3);
      break;
    }
    default: break;
  }
}

// Which agent is asking, unless it is the coordinator itself (the label already says Gist).
function cpWho(a) {
  const who = a.info.lens || humanKey(a.source);
  return /^gist$/i.test(String(who).trim()) ? '' : who;
}

// A check-in is Gist turning to you: a panel docked beside the agents (a sheet on a phone) that says what was
// found and where, your limit against it, what each option does, which one we'd pick, and when we'll pick it for you.
// The agent card behind the finding is lit up; the rest of the grid stays visible. Keys 1-3 answer.
const CP_REPLAY_MIN_OPEN = 4000;   // a replayed answer waits this long, so the question can be read
const CP_HOLD = 2500;              // how long "Answered: …" stays before folding into one line
const fmtClock = (s) => `${Math.floor(s / 60)}:${String(Math.max(0, s) % 60).padStart(2, '0')}`;

function cpSheetHost(run) {
  if (!run.els.sheet || !run.els.sheet.isConnected) {
    run.els.sheet = h('div', { class: 'checkpoints sheet' });
    document.body.append(run.els.sheet);
  }
  return run.els.sheet;
}
const cpAll = (run, sel) => [run.els.checkpoints, run.els.sheet].filter(Boolean).flatMap((c) => [...c.querySelectorAll(sel)]);

function cpTile(run, source) {
  const a = source && run.agents.get(source);
  return a && a.el ? a : null;
}

function cpLight(run, source, on) {
  const t = cpTile(run, source);
  run.els.stagesEl.classList.toggle('has-cited', !!(on && t));
  run.els.stagesEl.querySelectorAll('.tile.cited').forEach((el) => el.classList.remove('cited'));
  if (on && t) t.el.classList.add('cited');
}

function showCheckpoint(run, a, d) {
  clearCheckpoint(run, a.source);
  const opts = (d.options || []).map(String).filter(Boolean);
  if (!opts.length) return;
  const cons = Array.isArray(d.consequences) && d.consequences.length >= opts.length ? d.consequences : [];
  const rec = Number.isInteger(d.recommended) && d.recommended < opts.length ? d.recommended : 0;
  const ev = d.evidence && typeof d.evidence === 'object' ? d.evidence : null;
  const clash = d.clash && d.clash.limit && d.clash.found ? d.clash : null;
  const isGist = a.source === 'gist';
  const replay = !!(run.recorded || d.recomputed);
  const uid = 'cp-' + Math.random().toString(36).slice(2, 8);
  const cited = ev && cpTile(run, ev.source);
  const who = cpWho(a);

  const optBtns = opts.map((o, i) => h('button', {
    class: 'cp-opt' + (i === rec ? ' rec' : ''), type: 'button', 'data-opt': o, 'aria-keyshortcuts': String(i + 1),
    'aria-describedby': cons[i] ? `${uid}-c${i}` : null,
    onclick: () => pick(o),
  },
  h('span', { class: 'cp-key', 'aria-hidden': 'true' }, String(i + 1)),
  h('span', { class: 'cp-opt-main' },
    h('span', { class: 'cp-opt-label' }, unmask(o), i === rec && h('span', { class: 'cp-rec' }, 'Recommended')),
    cons[i] && h('span', { class: 'cp-cons', id: `${uid}-c${i}` }, unmask(cons[i])))));

  const evWhere = ev && (ev.site || ev.lens);
  const evidence = ev && ev.text && h('div', { class: 'cp-evidence' },
    h('span', { class: 'cp-label' }, evWhere ? `Found on ${evWhere}` : 'What we found'),
    h('p', { class: 'cp-ev-text' }, unmask(ev.text)),
    h('div', { class: 'cp-ev-links' },
      cited && h('button', { class: 'cp-ev-jump', type: 'button', onclick: () => {
        cited.el.scrollIntoView({ behavior: 'smooth', block: 'center' });
        cited.el.classList.remove('cited-pulse'); void cited.el.offsetWidth; cited.el.classList.add('cited-pulse');
      } }, `See it on the ${cited.info.lens || 'agent'} card`),
      ev.url && h('a', { href: ev.url, target: '_blank', rel: 'noopener' }, 'Open the page ↗')));

  const compare = clash && h('div', { class: 'cp-compare', role: 'group', 'aria-label': `${clash.label || 'Limit'}: your limit ${clash.limit}, found ${clash.found}` },
    h('div', { class: 'cp-cell' }, h('span', { class: 'cp-label' }, 'Your limit'), h('b', {}, clash.limit)),
    h('div', { class: 'cp-vs', 'aria-hidden': 'true' }, 'vs'),
    h('div', { class: 'cp-cell over' }, h('span', { class: 'cp-label' }, 'Found'), h('b', {}, clash.found)));

  const clock = h('span', { class: 'cp-clock' });
  const bar = h('span', { class: 'cp-bar' }, h('i', {}));
  const wait = !replay && Number(d.wait) > 0 ? Number(d.wait) : 0;
  const foot = h('div', { class: 'cp-foot' },
    replay ? h('span', {}, 'Replay: the answer from the recording is picked for you.')
      : wait ? [h('span', { role: 'timer', 'aria-live': 'off' }, 'If you don’t answer, I’ll go with ', h('b', {}, `“${unmask(opts[rec])}”`), ' in\u00a0', clock), bar]
        : h('span', {}, 'The agents wait for your answer.'));

  const panel = h('section', {
    class: 'checkpoint', role: 'dialog', 'aria-modal': 'false', 'aria-labelledby': `${uid}-q`, 'aria-describedby': clash || ev ? `${uid}-why` : null,
    'data-source': a.source, 'data-state': 'open', 'data-replay': replay ? '1' : null, tabindex: '-1',
  },
  h('div', { class: 'cp-head' },
    h('span', { class: 'cp-avatar', 'aria-hidden': 'true' }),
    h('div', { class: 'cp-from' }, isGist ? 'Gist has a question' : 'An agent needs you', who && h('span', { class: 'cp-who' }, who))),
  h('h2', { class: 'cp-q', id: `${uid}-q` }, unmask(d.question)),
  (clash || evidence) && h('div', { class: 'cp-why', id: `${uid}-why` }, compare, evidence),
  h('div', { class: 'cp-opts', role: 'group', 'aria-label': 'Your options, press 1 to ' + opts.length }, optBtns),
  foot);

  const cp = { panel, opts, optBtns, a, d, rec, isGist, replay, opened: Date.now(), done: false, timers: [], cited: ev && ev.source };
  panel._cp = cp;
  async function pick(o) {
    if (cp.done) return;
    settle(run, cp, o, 'you');
    try {
      if (MOCK) await mock.reply(run.id, a.source, o);
      else await api('POST', `/api/run/${run.id}/reply`, { source: a.source, text: o });
    } catch (err) { toast('Could not send that answer.'); }
    if (a.el && a.status === 'asking') { setStatus(run, a, 'working'); a.stepEl.textContent = `Got it: ${o}`; }
  }
  cp.pick = pick;

  if (wait) {
    const end = Date.now() + wait * 1000;
    const tick = () => {
      const left = Math.max(0, Math.ceil((end - Date.now()) / 1000));
      clock.textContent = fmtClock(left);
      bar.firstChild.style.width = `${(left / wait) * 100}%`;
      if (!left) { clearInterval(iv); clock.textContent = 'a moment'; }
    };
    const iv = setInterval(tick, 500); tick();
    cp.timers.push(() => clearInterval(iv));
  }

  // a phone gets a bottom sheet on the page itself: the screen's entrance transform would trap a fixed panel
  (matchMedia('(max-width: 1099px)').matches ? cpSheetHost(run) : run.els.checkpoints).append(panel);
  document.body.classList.add('checkin-open');
  cpLight(run, cp.cited, true);
  setBriefH();
  requestAnimationFrame(() => panel.focus({ preventScroll: true }));
}

function setBriefH() {
  const b = document.querySelector('.brief-bar');
  document.documentElement.style.setProperty('--brief-h', b && !b.hidden && b.offsetParent ? `${b.offsetHeight}px` : '0px');
}

// Answer it on screen: mark the pick, say so, then fold the panel into one line under the agents' heading.
function settle(run, cp, answer, how) {
  if (cp.done) return;
  cp.done = true;
  cp.timers.forEach((f) => f());
  const { panel } = cp;
  const btn = answer && (cp.optBtns.find((b) => b.dataset.opt.trim() === answer.trim()) || cp.optBtns.find((b) => answer.startsWith(b.dataset.opt.trim())));
  const label = btn ? btn.dataset.opt : (answer || 'Answered in the recording');
  panel.dataset.state = 'answered';
  cp.optBtns.forEach((b) => { b.disabled = true; b.setAttribute('aria-disabled', 'true'); });
  if (btn) { btn.classList.remove('choosing'); btn.classList.add('picked'); btn.setAttribute('aria-pressed', 'true'); }
  const said = how === 'you' ? 'You chose' : how === 'default' ? 'No answer, so I went with' : 'Answered';
  const foot = panel.querySelector('.cp-foot');
  foot.replaceChildren(h('span', { class: 'cp-said', role: 'status' }, h('span', { class: 'cp-tick', 'aria-hidden': 'true' }, '✓'), `${said}: `, h('b', {}, unmask(label))));
  panel.scrollTo({ top: panel.scrollHeight, behavior: 'smooth' });   // a short sheet: keep the answer in view
  const fold = () => {
    if (!panel.isConnected) return;
    if (run.els.decided) {                // folds into one line, pinned at the top of "Thinking out loud"
      run.els.thinkFeed.hidden = false;
      run.els.decided.append(h('li', { class: 'think-item fresh decided' }, h('span', { class: 'think-tag' }, cp.isGist ? 'Your call' : (cpWho(cp.a) || 'Your call')),
        h('span', { class: 'think-text' }, h('b', {}, `${said}: ${unmask(label)}`)), h('span', { class: 'think-q' }, unmask(cp.d.question))));
    }
    panel.classList.add('leaving');
    setTimeout(() => { panel.remove(); cpClosed(run, cp); }, 260);
  };
  setTimeout(fold, how === 'you' ? 900 : CP_HOLD);
}

function cpClosed(run, cp) {
  if (!cpAll(run, '.checkpoint[data-state=open]').length) {
    if (!cpAll(run, '.checkpoint').length) document.body.classList.remove('checkin-open');
    cpLight(run, cp.cited, false);
  }
}

// Mark a check-in answered (recorded replies, timeouts). In a replay the pick waits until the question has been on
// screen long enough to read, then the chosen option fills in, so it looks chosen rather than flashed.
function answerCheckpoint(run, source, answer) {
  cpAll(run, `.checkpoint[data-source="${CSS.escape(source)}"]`).forEach((panel) => {
    const cp = panel._cp;
    if (!cp || cp.done || cp.pending) return;
    const timedOut = !run.recorded && !cp.replay;
    const answerNow = () => {
      if (!cp.replay) return settle(run, cp, answer, timedOut ? 'default' : 'recorded');
      const btn = answer && cp.optBtns.find((b) => answer.startsWith(b.dataset.opt.trim()));
      if (btn) { btn.classList.add('choosing'); panel.dataset.state = 'choosing'; }
      setTimeout(() => settle(run, cp, answer, 'recorded'), btn ? 900 : 0);
    };
    cp.pending = true;
    const left = cp.replay ? CP_REPLAY_MIN_OPEN - (Date.now() - cp.opened) : 0;
    if (left > 0) setTimeout(answerNow, left); else answerNow();
  });
}

function clearCheckpoint(run, source) {
  cpAll(run, `.checkpoint[data-source="${CSS.escape(source)}"]`).forEach((c) => {
    if (c._cp && (c._cp.pending || c._cp.done)) return;   // answered: it folds itself away
    if (c._cp) c._cp.timers.forEach((f) => f());
    c.remove(); if (c._cp) cpClosed(run, c._cp);
  });
}

document.addEventListener('keydown', (e) => {
  const t = e.target;
  if (t && (t.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName))) return;
  if (e.metaKey || e.ctrlKey || e.altKey || !/^[1-9]$/.test(e.key)) return;
  const panel = state.run && state.run.els.checkpoints && cpAll(state.run, '.checkpoint[data-state=open]')[0];
  const cp = panel && panel._cp;
  if (!cp || cp.replay) return;
  const o = cp.opts[Number(e.key) - 1];
  if (o) { e.preventDefault(); cp.pick(o); }
});

const SHIELD = '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/><path d="m9 12 2 2 4-4"/></svg>';

const ESTIMATE_TIP = 'A rough guide, not a measured figure';

function evidenceChip(e, run) {
  const label = [e.lens, e.source].filter(Boolean).join(' · ');
  const indicative = e.indicative || (run && indicativeLens(run, e.lens));
  const attrs = { class: 'ev-chip', title: e.fact || '', 'data-indicative': indicative ? '1' : null };
  const kids = [e.shot && h('img', { class: 'ev-thumb', src: shotSrc(e.shot), alt: '', loading: 'lazy' }), label,
    indicative && h('span', { class: 'tag-indicative', title: ESTIMATE_TIP }, 'estimate')];
  return e.url ? h('a', { ...attrs, href: e.url, target: '_blank', rel: 'noopener' }, ...kids) : h('span', attrs, ...kids);
}

function indicativeLens(run, lens) {
  if (!lens) return false;
  for (const a of run.agents.values()) if (a.info.indicative && a.info.lens === lens) return true;
  return false;
}

// A reason is a plain string (older shape) or {text, brief_line, evidence:[...]}.
function reasonItem(t, r, ri, run) {
  if (r && typeof r === 'object') {
    const ev = Array.isArray(r.evidence) ? r.evidence : [];
    return h('li', {}, h('span', { class: 'reason-text' }, r.text || ''),
      r.brief_line && h('span', { class: 'serves' }, 'for: ' + r.brief_line),
      ev.length > 0 && h('div', { class: 'evidence' }, ev.map((e) => evidenceChip(e, run))));
  }
  return h('li', {}, String(r),
    (t.evidence || [])[ri] && h('div', { class: 'evidence' }, evidenceChip(t.evidence[ri], run)));
}

function priorityTable(areas) {
  const cols = [];
  areas.forEach((a) => Object.keys((a && a.by_priority) || {}).forEach((k) => { if (!cols.includes(k)) cols.push(k); }));
  if (!cols.length) return null;
  return h('div', { class: 'by-priority' }, h('h3', {}, 'By what matters to you'),
    h('table', {},
      h('thead', {}, h('tr', {}, h('th', {}, ''), cols.map((c) => h('th', {}, c)))),
      h('tbody', {}, areas.map((a) => h('tr', {}, h('td', { class: 'name' }, a.name),
        cols.map((c) => { const v = (a.by_priority || {})[c]; return h('td', { class: 'score' }, v == null ? '—' : String(v)); }))))));
}

// Facts for a card, minus any that just repeat the headline price.
function factsShown(t) {
  const digits = (x) => String(x ?? '').replace(/[^\d]/g, '');
  const head = digits(t.price);
  return Object.entries(t.facts || {}).filter(([k, v]) => !(head && /price/i.test(k) && digits(v) === head));
}

// ---------------------------------------------------------------- shortlist card
const GLANCE_ICON = (() => {
  const svg = (d) => `<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">${d}</svg>`;
  const coin = svg('<rect x="2.5" y="6" width="19" height="12" rx="2"/><circle cx="12" cy="12" r="2.6"/><path d="M6 9.5v5M18 9.5v5"/>');
  const bed = svg('<path d="M3 18V7M3 13h18v5M21 13a3 3 0 0 0-3-3h-7v3"/><circle cx="7" cy="10.5" r="1.5"/>');
  const clock = svg('<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>');
  const star = svg('<path d="m12 3 2.7 5.6 6.1.9-4.4 4.3 1 6.1L12 17l-5.4 2.9 1-6.1-4.4-4.3 6.1-.9z"/>');
  const leaf = svg('<path d="M5 19c8 0 14-6 14-14-8 0-14 5-14 13z"/><path d="M5 19 13 11"/>');
  const key = svg('<circle cx="8" cy="15" r="4"/><path d="m11 12 9-9M17 6l2 2"/>');
  const ruler = svg('<path d="M3 17 17 3l4 4L7 21z"/><path d="m7 13 2 2M10 10l2 2M13 7l2 2"/>');
  const check = svg('<circle cx="12" cy="12" r="9"/><path d="m8 12 3 3 5-6"/>');
  const pin = svg('<path d="M12 22s7-7.1 7-12.5A7 7 0 0 0 5 9.5C5 14.9 12 22 12 22z"/><circle cx="12" cy="9.5" r="2.5"/>');
  const dot = svg('<circle cx="12" cy="12" r="3"/>');
  const grid = svg('<rect x="4" y="4" width="7" height="7" rx="1.5"/><rect x="13" y="4" width="7" height="7" rx="1.5"/><rect x="4" y="13" width="7" height="7" rx="1.5"/><rect x="13" y="13" width="7" height="7" rx="1.5"/>');
  const doc = svg('<path d="M7 3h7l4 4v14H7z"/><path d="M14 3v4h4M10 12h5M10 16h5"/>');
  return { money: coin, count: grid, minutes: clock, rating: star, yesno: check, text: doc,
    outdoor: leaf, tenure: key, size: ruler, bool: check, place: pin, default: dot };
})();

function glanceItem(g) {
  const missing = g.value == null || g.value === '';
  const val = missing ? 'Not found' : typeof g.value === 'boolean' ? (g.value ? 'Yes' : 'No')
    : g.kind === 'minutes' && /^\d+(\.\d+)?$/.test(String(g.value)) ? `${g.value} min` : String(g.value);
  const tip = [g.label, g.source && `from ${g.source}`].filter(Boolean).join(' · ');
  const kids = [h('span', { class: 'g-icon', html: GLANCE_ICON[g.icon] || GLANCE_ICON[g.kind] || GLANCE_ICON.default }),
    h('span', { class: 'g-text' }, h('b', { class: 'g-value' }, val), h('span', { class: 'g-label' }, g.label || humanKey(g.key || '')))];
  const attrs = { class: 'glance-item' + (missing ? ' missing' : ''), title: tip, 'data-key': g.key || null, 'data-kind': g.kind || null };
  return g.url && !missing ? h('a', { ...attrs, href: g.url, target: '_blank', rel: 'noopener' }, ...kids) : h('div', attrs, ...kids);
}


// The pick's own photo, else its best screenshot as evidence, else a neutral placeholder.
// Only images of THIS pick: a photo an agent reported for it, else a screenshot of its own page
// (a finding whose url is the pick's url). Never a search page or a page about something else.
const sameUrl = (a, b) => { const n = (u) => String(u || '').split('#')[0].replace(/[?].*$/, '').replace(/\/$/, ''); return !!a && n(a) === n(b); };

function photoChain(t, run) {
  // Evidence screenshots are skipped: they can come from a search page that only mentions this pick.
  const shots = [];
  const own = run && run.pageShots && t.url && [...run.pageShots.entries()].find(([u]) => sameUrl(u, t.url));
  if (own) shots.push(own[1]);
  const chain = [];
  const photo = t.photo || (t.facts && t.facts.photo) || (run && run.photos && t.url && run.photos.get(t.url));
  if (photo) chain.push(photo.startsWith('/') || photo.startsWith('data:') ? photo : `/api/photo?u=${encodeURIComponent(photo)}`);
  if (shots[0]) chain.push(shotSrc(shots[0]));
  return chain;
}

// Try each source; skip errors, non-images and the server's own placeholder (X-Gist-Shot). None left → onNone().
async function loadPhoto(img, chain, onNone) {
  await new Promise((r) => setTimeout(r, 0));     // let the card reach the page first
  for (let i = 0; i < chain.length; i++) {
    const src = chain[i];
    if (src.startsWith('data:')) { img.src = src; img.dataset.fallback = String(i); return; }
    try {
      const r = await fetch(src);
      const type = r.headers.get('content-type') || '';
      if (!r.ok || r.headers.get('x-gist-shot') || !type.startsWith('image/')) continue;
      img.src = URL.createObjectURL(await r.blob());
      img.dataset.fallback = String(i);
      return;
    } catch (e) { /* next */ }
  }
  onNone();
}

// A calm stand-in: soft gradient, a picture glyph, the pick's first line, and a plain word that there's no photo.
const PHOTO_ICON = '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="4" width="18" height="16" rx="2.5"/><circle cx="9" cy="10" r="1.8"/><path d="m21 16-5-5-9 9"/></svg>';
function photoPlaceholder(t) {
  const street = String(t.title || '').split(',')[0].trim();
  return h('div', { class: 'ph-none' }, h('span', { class: 'ph-icon', 'aria-hidden': 'true', html: PHOTO_ICON }),
    street && h('b', {}, street), h('span', {}, 'No photo to show'));
}

function isChecked(run, t) {
  const c = run.checked || [];
  return c.some((x) => (typeof x === 'string' ? sameUrl(x, t.url) || x === t.title : x && (sameUrl(x.url, t.url) || (x.title && x.title === t.title))));
}

function choiceCard(run, t, i) {
  const img = h('img', { class: 'rc-photo', alt: t.title || '' });
  loadPhoto(img, photoChain(t, run), () => { img.replaceWith(photoPlaceholder(t)); });
  const reasons = (t.reasons || []).slice(0, 3);
  // Prefer a reason tied to a line of the brief; the listing's own blurb only if there is none.
  const first = reasons.find((r) => r && typeof r === 'object' && r.brief_line) || reasons[0];
  const why = first && typeof first === 'object' ? first.text : first;
  // The two strongest reasons show with their sources; the brief-tied one leads.
  const shownReasons = (first ? [first, ...reasons.filter((r) => r !== first)] : reasons).slice(0, 2);
  const restReasons = reasons.filter((r) => !shownReasons.includes(r));
  const extraEv = (t.evidence || []).slice(Math.min(3, reasons.length));
  const digits = (x) => String(x ?? '').replace(/[^\d]/g, '');
  const head = digits(t.price);   // the headline price is already big above: don't repeat it in the row
  const glance = (Array.isArray(t.glance) ? t.glance : []).filter((g) => !(head && g.kind === 'money' && digits(g.value) === head));
  const price = t.price != null && t.price !== '' ? (typeof t.price === 'number' ? fmtNum(t.price, '£') : t.price) : '';
  const cta = h('button', { class: 'btn secondary rc-cta', hidden: true, onclick: () => openAct(run, cta.dataset.act) }, 'Next steps');
  const card = h('article', { class: 'rcard', 'data-rank': i + 1 },
    h('div', { class: 'rc-media' }, img, h('span', { class: 'rank-badge' }, i + 1),
      isChecked(run, t) && h('span', { class: 'rc-checked', title: 'An agent opened this page and checked the details' }, '✓ Checked on the page')),
    h('div', { class: 'rc-body' },
      price && h('div', { class: 'price' }, price),
      h('div', { class: 'rc-where' }, t.area && h('span', { class: 'area' }, t.area), h('h3', {}, t.title)),
      glance.length > 0 && h('div', { class: 'glance', 'data-slot': 'glance' }, glance.map(glanceItem)),
      !glance.length && factsShown(t).length > 0 && h('div', { class: 'facts' },
        factsShown(t).map(([fk, v]) => h('span', { class: 'fact' }, humanKey(fk) + ': ', h('b', {}, typeof v === 'boolean' ? (v ? 'yes' : 'no') : String(v))))),
      why && h('div', { class: 'rc-why' }, h('span', { class: 'reasons-title' }, 'Why it fits you'),
        h('ul', { class: 'reasons' }, shownReasons.map((r) => reasonItem(t, r, reasons.indexOf(r), run)))),
      (restReasons.length > 0 || extraEv.length > 0) && h('details', { class: 'rc-evidence' },
        h('summary', {}, `More evidence (${restReasons.length + extraEv.length})`),
        restReasons.length > 0 && h('ul', { class: 'reasons' }, restReasons.map((r) => reasonItem(t, r, reasons.indexOf(r), run))),
        extraEv.length > 0 && h('div', { class: 'evidence more' },
          h('span', { class: 'ev-label' }, 'Also checked'), extraEv.map((e) => evidenceChip(e, run)))),
      h('div', { class: 'rc-actions' }, cta,
        t.url && h('a', { class: 'open', href: t.url, target: '_blank', rel: 'noopener' }, 'See it on the site →'))));
  card._cta = cta;
  return card;
}

// After act.proposed: each pick's primary button opens its own action card (book-N pairs with pick N).
function linkPicksToActs(run, actions) {
  run.els.results.querySelectorAll('.rcard').forEach((card) => {
    const n = card.dataset.rank;
    const a = actions.find((x) => x.kind !== 'calendar' && String(x.id).endsWith('-' + n));
    if (!a || !card._cta) return;
    card._cta.dataset.act = a.id;
    card._cta.textContent = String(a.title || 'Next steps').split(':')[0].trim();
    card._cta.hidden = false;
  });
}

function openAct(run, id) {
  const c = run.acts && run.acts.get(id);
  if (!c) return;
  goStep(run, 'act');
  setTimeout(() => c.card.scrollIntoView({ behavior: 'smooth', block: 'center' }), 50);
  c.card.classList.remove('spotlight'); void c.card.offsetWidth; c.card.classList.add('spotlight');
  setTimeout(() => c.card.querySelector('button')?.focus({ preventScroll: true }), 500);
}

function renderResults(run, d) {
  const top = d.top || [];
  const areas = d.areas || [];
  const ruled = Array.isArray(d.ruled_out) ? d.ruled_out : [];
  const maxScore = Math.max(1, ...areas.map((a) => Number(a.score) || 0));
  const scale = maxScore <= 1 ? 1 : maxScore <= 5 ? 5 : maxScore <= 10 ? 10 : 100;
  run.top = top;
  run.checked = Array.isArray(d.checked) ? d.checked : [];
  const checks = Array.isArray(d.caveats) && d.caveats.length ? d.caveats.map(String) : splitNote(d.note);
  const more = (label, ...kids) => h('details', { class: 'more-detail' }, h('summary', {}, label), h('div', { class: 'more-body' }, ...kids));
  const el = h('section', { class: 'results' },
    h('div', { class: 'results-head' },
      h('div', {}, h('div', { class: 'eyebrow' }, 'Your shortlist'), h('h2', {}, top.length === 1 ? 'The one that fits you best' : top.length ? `The ${Math.min(3, top.length)} that fit you best` : 'No shortlist this time'),
        d.headline && h('p', { class: 'headline' }, d.headline))),
    top.length ? h('div', { class: 'top3' }, top.slice(0, 3).map((t, i) => choiceCard(run, t, i)))
      : h('div', { class: 'results-empty' }, !d.headline && h('p', {}, 'Nothing we found was good enough to put in front of you.'),
        h('p', { class: 'results-hint' }, 'Change a line of your brief and run it again, or try a broader goal.')),
    top.length < 3 && ruled.length > 0 && h('div', { class: 'results-close' },
      h('h3', {}, top.length ? 'Why the others didn’t make it' : 'Close, but not quite'), ruledList(ruled.slice(0, 5))));
  // The extra panels (why these areas, ruled out, things to check) are held back for now: the picks speak first.
  void ruled; void checks; void more; void scale;
  run.els.results.replaceChildren(el);
  run.hasResults = true;
  if (run.lastActions) linkPicksToActs(run, run.lastActions);   // a later synthesis keeps the cards' next-step buttons
  if (run.acts) run.acts.forEach((c) => { if (c.refreshPick) c.refreshPick(); });
  offerShortlist(run);
}

function areasTable(areas, scale) {
  return h('div', { class: 'areas' }, h('h3', {}, `${areas.length} areas compared`),
      h('table', {}, h('tbody', {}, areas.map((a) => h('tr', {},
        h('td', { class: 'name' }, a.name), h('td', { class: 'sum' }, a.summary || ''),
        h('td', { class: 'score' }, a.score != null && h('div', { class: 'bar' },
          h('span', {}, h('i', { style: `width:${Math.max(4, Math.min(100, (Number(a.score) / scale) * 100))}%` })),
          h('b', {}, String(a.score)))))))));
}

function ruledList(ruled) {
  return h('div', { class: 'ruled-out' },
    h('ul', {}, ruled.map((r) => h('li', {}, h('b', {}, r.title || ''), r.why ? ' — ' + r.why : '',
      r.brief_line && h('span', { class: 'serves' }, 'rules out: ' + r.brief_line)))));
}

// The synthesis note as separate points: lines, bullets or sentences.
function splitNote(note) {
  if (!note) return [];
  const text = String(note).trim();
  let parts = text.split(/\n+|\s*[•·]\s+|;\s+/).map((x) => x.replace(/^[-*\d.)\s]+/, '').trim()).filter(Boolean);
  if (parts.length < 2) parts = text.split(/(?<=[.!?])\s+(?=[A-Z])/).map((x) => x.trim()).filter(Boolean);
  return parts;
}

// ---------------------------------------------------------------- act stage: one flow, approve, then a final Send per pick
async function actCall(run, id, verb) {
  if (MOCK) return mock.act(run.id, id, verb);
  return api('POST', `/api/run/${run.id}/act/${encodeURIComponent(id)}/${verb}`, {});
}

// Approve every request still waiting, one call per card (never the calendar, never Send).
async function approveEach(run) {
  const todo = [...run.acts.values()].filter((c) => c.kind !== 'calendar' && c.state === 'proposed');
  for (const c of todo) {
    try { await actCall(run, c.id, 'approve'); actState(run, c.id, 'working'); } catch (e) { toast('Couldn’t approve one of them; try its own Approve.'); }
  }
}

const ACT_LABEL = { proposed: 'waiting', working: 'filling the form', ready: 'ready to send', sending: 'sending', sent: 'sent ✓', done: 'done', declined: 'not sent', error: 'didn’t work' };
const BUY_LABEL = { proposed: 'waiting', working: 'going to checkout', ready: 'ready to pay', sending: 'paying', sent: 'ordered ✓', done: 'done', declined: 'not bought', error: 'stopped', handoff: 'ready for you to pay' };
const labelFor = (c, state) => ((c.kind === 'checkout' ? BUY_LABEL : ACT_LABEL)[state] || state);
const PHONE = '<svg width="36" height="36" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="6" y="2" width="12" height="20" rx="2"/><path d="M11 18h2"/></svg>';
const CAL = '<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="5" width="18" height="16" rx="2"/><path d="M3 10h18M8 3v4M16 3v4"/></svg>';

const actPrefix = (a) => String((a && a.title) || '').split(':')[0].trim();

function renderActs(run, actions) {
  run.acts = new Map();
  const books = actions.filter((x) => x.kind !== 'calendar');
  const cal = actions.find((x) => x.kind === 'calendar');
  const prefix = actPrefix(books[0]) || 'Take the next step';
  // The calendar runs by itself (unless it needs a tap: x.tap). "Approve all" approves each request (one POST per card); every card still
  // stops at its own Send, so nothing goes out without that card's tap. There is no "send all".
  const allBtn = books.length > 1 && h('button', { class: 'btn lg act-all', onclick: async () => {
    allBtn.disabled = true;
    await approveEach(run);
    allBtn.hidden = true;
  } }, 'Approve all');
  const list = h('div', { class: 'act-list' });
  const doneLine = h('div', { class: 'act-done', 'data-slot': 'act-done', hidden: true });
  const panel = h('section', { class: 'acts', 'data-slot': 'act', 'data-state': 'open' },
    h('div', { class: 'act-hero' },
      h('div', { class: 'eyebrow' }, 'Next steps'),
      h('h2', {}, books.length === 1 && books[0].kind === 'checkout' ? `${books[0].title || prefix}?`
        : books.length ? `${prefix} for ${books.length === 1 ? 'this one' : books.length === 2 ? 'both' : `all ${books.length}`}?` : 'Want us to take it from here?'),
      h('p', { class: 'sub' }, books.some((x) => x.kind === 'checkout')
        ? 'We take each one as far as the payment page and stop. Nothing is paid until you press Pay on that card.'
        : 'We fill in each form and stop. Nothing goes out until you press Send on that card.'),
      allBtn && h('div', { class: 'act-hero-buttons' }, allBtn, h('span', { class: 'act-choose' }, 'or approve them one by one below'))),
    list, doneLine);
  run.els.actPanel = panel;
  run.els.actAll = allBtn || null;
  run.els.actDone = doneLine;
  if (cal) list.append(calendarRow(run, cal));
  books.forEach((x) => list.append(bookCard(run, x)));
  run.els.actsEl = run.els.actsSlot;
  run.els.actsSlot.replaceChildren(panel);
  run.els.toAct.textContent = books.length ? `Next: ${prefix.toLowerCase()} →` : 'Next steps →';
  run.els.toAct.hidden = !actions.length || !(run.top || []).length;   // no picks: nothing to take further
  if (run.slots) actSlots(run, run.slots);
}

function calendarRow(run, x) {
  const status = h('div', { class: 'cal-status' }, 'Checking your calendar…');
  const btns = h('div', { class: 'act-buttons' });
  const card = h('article', { class: 'act-card cal-row', 'data-id': x.id, 'data-kind': 'calendar', 'data-state': 'proposed' },
    h('span', { class: 'cal-icon', html: CAL }),
    h('div', { class: 'cal-main' }, h('div', { class: 'cal-title' }, x.title || 'Your calendar'), status),
    h('span', { class: 'pill proposed', 'data-state': 'proposed' }, ACT_LABEL.proposed), btns);
  const c = { ...x, card, body: card.querySelector('.cal-main'), status, btns, pill: card.querySelector('.pill'), state: 'proposed' };
  run.acts.set(x.id, c);
  if (x.tap) {   // this read starts a paid agent: it waits for the person's own tap
    status.textContent = 'Tap to check your calendar for free times';
    setButtons(run, c, [['Check my calendar', 'approve', 'primary'], ['Use my saved times', 'decline', 'ghost']]);
    return card;
  }
  c.pill.textContent = 'checking';                       // it starts on its own; there is nothing to approve here
  return card;
}

function pickFor(run, id) {
  const m = /-(\d+)$/.exec(String(id));
  return m && run.top ? run.top[Number(m[1]) - 1] : null;
}

function bookCard(run, x) {
  const pick = pickFor(run, x.id) || {};
  let thumb = h('img', { class: 'ac-thumb', alt: '' });
  const paint = (pk) => {
    const img = h('img', { class: 'ac-thumb', alt: '' });
    thumb.replaceWith(img); thumb = img;
    loadPhoto(img, photoChain(pk, run), () => { const ph = photoPlaceholder(pk); ph.classList.add('ac-thumb'); thumb.replaceWith(ph); thumb = ph; });
  };
  const step = h('div', { class: 'act-step' }, 'Waiting for your go-ahead');
  const mail = h('div', { class: 'ac-mail' }, h('div', { class: 'ac-mail-empty' }, 'The message appears here once the form is filled.'));
  const shotBox = h('div', { class: 'ac-shotbox' }, h('div', { class: 'ac-shot-empty' }, 'Live form'));
  const btns = h('div', { class: 'act-buttons' });
  const pill = h('span', { class: 'pill proposed', 'data-state': 'proposed' }, ACT_LABEL.proposed);
  const card = h('article', { class: 'act-card book' + (x.kind === 'checkout' ? ' checkout' : ''), 'data-id': x.id, 'data-kind': x.kind || 'book', 'data-state': 'proposed' },
    h('div', { class: 'ac-pick' }, thumb,
      h('div', { class: 'ac-pick-text' }, pick.price != null && pick.price !== '' && h('div', { class: 'ac-price' }, typeof pick.price === 'number' ? fmtNum(pick.price, '£') : pick.price),
        h('h3', {}, pick.title || x.title || x.id), (pick.area || (!pick.price && x.detail)) && h('div', { class: 'act-detail' }, pick.area || x.detail))),
    h('div', { class: 'ac-middle' }, h('div', { class: 'act-top' }, pill, step), mail, btns),
    shotBox);
  const c = { ...x, card, body: card.querySelector('.ac-middle'), mail, shotBox, btns, pill, stepEl: step, shotTimer: null, state: 'proposed' };
  c.refreshPick = () => { const pk = pickFor(run, x.id); if (pk) paint(pk); };
  paint(pick);
  if (x.kind === 'checkout') mail.firstChild.textContent = 'The order summary appears here once the basket is at the checkout.';
  run.acts.set(x.id, c);
  setButtons(run, c, [['Approve', 'approve', 'primary'], ['Not now', 'decline', 'ghost']]);
  return card;
}

function setButtons(run, c, defs) {
  c.btns.replaceChildren(...defs.map(([label, verb, kind]) => h('button', {
    class: 'act-btn btn ' + kind, 'data-verb': verb,
    onclick: async () => {
      c.btns.querySelectorAll('button').forEach((b) => (b.disabled = true));
      try {
        await actCall(run, c.id, verb);
        if (verb === 'approve' && c.state === 'proposed') actState(run, c.id, 'working');
        if (verb === 'decline') actState(run, c.id, 'declined');
        if (verb === 'send' && c.state === 'ready') actState(run, c.id, 'sending');
      } catch (e) { toast('That didn’t go through.'); c.btns.querySelectorAll('button').forEach((b) => (b.disabled = false)); }
    },
  }, label)));
}

function actState(run, id, state, err) {
  const c = run.acts && run.acts.get(id);
  if (!c) return;
  if (state === 'done' && c.state === 'sent') state = 'sent';           // keep "sent ✓" visible
  if (state === 'done' && c.handoff) state = 'handoff';                 // keep "Pay on <shop>" visible
  if (['declined', 'sent', 'ready', 'sending'].includes(c.state) && state === 'working') return;
  c.state = state;
  c.card.dataset.state = state;
  c.pill.className = 'pill ' + state; c.pill.dataset.state = state; c.pill.textContent = labelFor(c, state);
  if (state !== 'ready') clearInterval(c.shotTimer);
  if (c.kind === 'calendar') {
    if (state === 'working') { c.status.textContent = 'Checking your calendar…'; c.pill.textContent = 'checking'; }
    if (state === 'declined') { c.status.textContent = 'Skipped: using your saved free times'; c.pill.textContent = 'skipped'; }
    if (state === 'error') c.status.textContent = err || 'Couldn’t read the calendar';
    c.btns.replaceChildren();
  } else {
    if (state === 'working') { c.btns.replaceChildren(); if (c.stepEl.textContent.startsWith('Waiting for your')) c.stepEl.textContent = 'Opening the site…'; }
    if (state === 'sending') c.btns.replaceChildren(h('span', { class: 'act-note' }, 'Sending…'));
    if (state === 'declined') { c.btns.replaceChildren(h('span', { class: 'act-note' }, c.kind === 'checkout' ? 'Not bought' : 'Not sent')); c.stepEl.textContent = ''; }
    if (state === 'done') c.btns.replaceChildren(h('span', { class: 'act-note' }, 'Done ✓'));
    if (state === 'error') {
      const calm = /^(stopped\b|nothing was bought: stopped)/i.test(err || '');   // a guard or an honest stop, not a failure
      c.btns.replaceChildren(h('span', { class: 'act-note' + (calm ? ' act-calm' : ' act-error') }, calm ? capFirst(err) : (err || 'Something went wrong')));
      c.stepEl.textContent = '';
    }
  }
  if (run.els.actAll && ![...run.acts.values()].some((x) => x.kind !== 'calendar' && x.state === 'proposed')) run.els.actAll.hidden = true;
  actSummary(run);
}

const capFirst = (x) => String(x || '').replace(/^./, (m) => m.toUpperCase());

// When nothing is pending: one line saying what happened.
function actSummary(run) {
  const all = [...run.acts.values()].filter((c) => c.kind !== 'calendar');
  if (!all.length || all.some((c) => !['sent', 'declined', 'error', 'done', 'handoff'].includes(c.state))) return;
  const reqs = all.filter((c) => c.kind !== 'checkout');
  const buys = all.filter((c) => c.kind === 'checkout');
  const parts = [];
  const sent = reqs.filter((c) => c.state === 'sent').length;
  if (reqs.length) parts.push(sent ? `${sent} ${sent === 1 ? 'request' : 'requests'} sent${reqs.length - sent ? `, ${reqs.length - sent} not sent` : ''}` : 'No requests sent');
  const ordered = buys.filter((c) => c.state === 'sent').length;
  const handed = buys.filter((c) => c.state === 'handoff').length;
  if (ordered) parts.push(`${ordered} ${ordered === 1 ? 'order' : 'orders'} placed`);
  if (handed) parts.push(`${handed} ready for you to pay`);
  if (buys.length && !ordered && !handed) parts.push('nothing bought');
  run.els.actDone.hidden = false;
  run.els.actDone.textContent = capFirst(parts.join('; ')) + '.';
}

function actStep(run, id, text) {
  const c = run.acts.get(id);
  if (c.state === 'proposed') actState(run, id, 'working');
  if (c.kind === 'calendar') { if (!c.card.dataset.needsYou) c.status.textContent = PRIVACY ? 'Checking your calendar…' : (text || ''); return; }
  c.stepEl.textContent = unmask(text);
  c.stepEl.classList.remove('flash'); void c.stepEl.offsetWidth; c.stepEl.classList.add('flash');
}

// The calendar agent is waiting for the owner to approve a sign-in on their phone. Cleared by calendar.slots.
function actNeedsYou(run, d) {
  const c = run.acts && (run.acts.get(d.id || 'calendar') || [...run.acts.values()].find((x) => x.kind === 'calendar'));
  if (!c) return;
  c.card.dataset.needsYou = '1';
  c.card.querySelector('.act-needs')?.remove();
  const box = h('div', { class: 'act-needs', role: 'alert' },
    h('span', { class: 'act-needs-icon', html: PHONE }), h('span', { class: 'act-needs-text' }, d.message || 'Check your phone'));
  if (c.kind === 'calendar') c.card.append(box);
  else { c.body.prepend(box); c.card.scrollIntoView({ behavior: 'smooth', block: 'center' }); }
}

function actSlots(run, d) {
  run.slots = d;
  if (!run.acts) return;
  run.acts.forEach((c) => {
    if (c.kind !== 'calendar') return;
    c.card.querySelector('.act-needs')?.remove(); delete c.card.dataset.needsYou;
    const slots = d.slots || [];
    c.status.replaceChildren(h('div', { class: 'act-slots', 'data-source': d.source || '' },
      slots.length ? h('span', { class: 'slots-label' }, 'Free:') : h('span', { class: 'act-note' }, 'No free times found'),
      slots.map((x) => h('span', { class: 'slot' }, x.label || [x.start, x.end].filter(Boolean).join(' – '))),   // free times only
      d.note && h('div', { class: 'act-note' }, d.note)));
  });
}

// The details line: an object {name, email, phone} or a ready-made string.
function detailsLine(d) {
  if (!d) return '';
  if (typeof d === 'string') return unmask(d);
  if (Array.isArray(d)) {                      // [{label, value}]: show which details are filled in, never the values
    const parts = d.filter((x) => x && (x.label || x.value)).map((x) => (PRIVACY ? `${x.label || ''} ${MASK}`.trim() : `${x.label ? x.label + ': ' : ''}${x.value ?? ''}`));
    return parts.length ? `${parts.join(' · ')} — your details` : '';
  }
  if (PRIVACY && typeof d === 'object') return Object.keys(d).map((k) => `${humanKey(k)} ${MASK}`).join(' · ');
  return Object.values(d).filter((v) => v != null && v !== '' && typeof v !== 'boolean').join(' · ');
}

function actReady(run, d) {
  const c = run.acts && run.acts.get(d.id);
  if (!c) return;
  if (d.kind === 'checkout' || c.kind === 'checkout') { checkoutReady(run, c, d); return; }
  if (run.step !== 'act') toast('A form is filled and waiting for your Send.');
  actState(run, d.id, 'ready');
  clearCheckpoint(run, d.id);          // any question this agent asked is behind it now
  c.stepEl.textContent = 'Filled in and stopped before sending';
  const fields = d.fields && typeof d.fields === 'object' ? Object.entries(d.fields).filter(([, v]) => typeof v !== 'boolean' && v !== 'true' && v !== 'false') : [];
  const details = detailsLine(d.details);
  c.mail.replaceChildren(
    d.to && h('div', { class: 'ac-to' }, h('span', {}, 'To: '), h('b', {}, d.to)),
    d.message ? h('blockquote', { class: 'ac-message' }, unmask(d.message))
      : fields.length > 0 && h('table', { class: 'act-fields' }, h('tbody', {}, fields.map(([k, v]) => h('tr', {}, h('th', {}, humanKey(k)), h('td', {}, PRIVACY ? MASK : String(v)))))),
    details && h('div', { class: 'ac-details' }, Array.isArray(d.details) ? details : [h('span', {}, 'Your details: '), details]));
  if (d.shot) {
    const fresh = () => (d.shot.startsWith('data:') ? d.shot : d.shot + (d.shot.includes('?') ? '&' : '?') + 't=' + Date.now());
    const img = h('img', { class: 'act-shot', alt: 'The filled form', src: fresh() });
    c.shotBox.replaceChildren(privateShot(img));
    if (!d.shot.startsWith('data:')) c.shotTimer = setInterval(() => { img.src = fresh(); }, 3000);
  }
  setButtons(run, c, [[d.to ? `Send to ${d.to}` : 'Send', 'send', 'primary lg'], ['Don’t send', 'decline', 'ghost']]);
}

// An act-stage screenshot: blurred, labelled and not zoomable in privacy mode.
function privateShot(img) {
  if (!PRIVACY) { img.onclick = () => zoomImage(img.src); img.title = 'Click to zoom'; return img; }
  img.removeAttribute('title');
  img.onclick = null;
  return h('div', { class: 'private-shot', 'data-private': '1' }, img, h('span', { class: 'private-label' }, 'Hidden for privacy'));
}

function zoomImage(src) {
  const ov = h('div', { class: 'zoom', role: 'dialog', onclick: () => ov.remove() }, h('img', { src, alt: '' }));
  document.body.append(ov);
}

// Checkout: an order summary beside the live checkout page; Pay only when a card is set up, else a hand-off link.
function checkoutReady(run, c, d) {
  if (run.step !== 'act') toast('Your basket is at the checkout, waiting for you.');
  c.kind = 'checkout';
  clearCheckpoint(run, d.id);
  actState(run, d.id, 'ready');
  c.stepEl.textContent = 'Stopped at the payment page';
  const row = (k, v) => v != null && v !== '' && h('div', { class: 'co-row' }, h('span', {}, k), h('b', {}, String(v)));
  c.mail.replaceChildren(h('div', { class: 'co-summary' },
    h('div', { class: 'co-item' }, h('b', {}, unmask(d.item || c.title || '')), d.variant && h('span', {}, unmask(d.variant))),
    d.total != null && d.total !== '' && h('div', { class: 'co-total' }, String(d.total)),
    row('Delivery', unmask(d.delivery_date)), row('Returns', unmask(d.returns)), row('From', d.shop),
    d.max_spend != null && d.max_spend !== '' && h('div', { class: 'co-limit' }, `Your limit: ${d.max_spend}`)));
  if (d.shot) {
    const fresh = () => (d.shot.startsWith('data:') ? d.shot : d.shot + (d.shot.includes('?') ? '&' : '?') + 't=' + Date.now());
    const img = h('img', { class: 'act-shot', alt: 'The checkout page', src: fresh() });
    c.shotBox.replaceChildren(privateShot(img));
    if (!d.shot.startsWith('data:')) { clearInterval(c.shotTimer); c.shotTimer = setInterval(() => { img.src = fresh(); }, 3000); }
  }
  if (d.pay) {
    setButtons(run, c, [[d.total ? `Pay ${d.total}` : 'Pay', 'send', 'primary lg'], ['Don’t buy', 'decline', 'ghost']]);
    if (d.button) c.btns.append(h('div', { class: 'co-hint' }, `Holo will press “${d.button}”`));
  } else {
    c.handoff = d.handoff_url || true;
    c.btns.replaceChildren(d.handoff_url
      ? h('a', { class: 'btn lg act-handoff', href: d.handoff_url, target: '_blank', rel: 'noopener' }, `Pay on ${d.shop || 'the shop’s site'} →`)
      : h('span', { class: 'act-note' }, 'Ready for you to pay on the shop’s site'),
    h('div', { class: 'co-hint' }, 'No card is set up, so you pay yourself. Nothing has been paid.'));
  }
}

function actSent(run, d) {
  const c = run.acts && run.acts.get(d.id);
  if (!c) return;
  if (c.kind === 'checkout') {
    actState(run, d.id, 'sent');
    c.card.querySelector('.act-needs')?.remove();
    c.stepEl.textContent = d.paid === false ? 'Order placed (not paid yet)' : 'Paid and ordered';
    c.btns.replaceChildren(h('span', { class: 'act-sent' }, `Ordered ✓${d.order ? ' ' + unmask(d.order) : ''}`), d.confirmation && h('div', { class: 'act-confirmation' }, unmask(d.confirmation)));
    actSummary(run);
    return;
  }
  actState(run, d.id, 'sent');
  let when = '';
  try { when = d.sent_at ? new Date(d.sent_at).toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' }) : ''; } catch (e) { /* ignore */ }
  c.stepEl.textContent = when ? `Sent at ${when}` : 'Sent';
  c.btns.replaceChildren(h('span', { class: 'act-sent' }, 'Sent ✓'), d.confirmation && h('div', { class: 'act-confirmation' }, unmask(d.confirmation)));
  actSummary(run);
}

// ---------------------------------------------------------------- replay key
async function startReplay() {
  try {
    const r = await api('GET', '/api/replay');
    startRunView(r.run, true);
  } catch (e) { toast('No recorded run available.'); }
}
document.addEventListener('keydown', (e) => {
  const t = e.target;
  if (t && (t.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName))) return;
  if (e.metaKey || e.ctrlKey || e.altKey) return;
  if (e.key === 'r' || e.key === 'R') { e.preventDefault(); startReplay(); }
});

// ---------------------------------------------------------------- boot
// The name in the corner starts over: back to the goal screen with nothing carried along.
document.getElementById('brand').addEventListener('click', (e) => { e.preventDefault(); location.assign(location.pathname + location.search); });
if (MOCK) mock = (await import('/web/mock.js')).createMock(qs);
screenStart();
