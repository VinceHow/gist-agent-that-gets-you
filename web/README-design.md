# Gist web UI: hooks for design

Three files, no build: `index.html`, `app.js` (vanilla ES module), `style.css` (all styles, CSS variables at the top in
`:root`). `mock.js` holds offline sample data and is only loaded with `?mock=1`.

- Run against the backend: `uvicorn app.server:app --port 8000`, open `http://localhost:8000/` (add `?pack=<name>` to
  prefill that pack's example).
- Run without the backend: `python3 -m http.server 8765` from the repo root, open
  `http://localhost:8765/web/index.html?mock=1` (`&fast` speeds the mock run up 20x; `&noask` auto-answers check-ins).
- Press `R` anywhere (outside a text field) to play the recorded run.
- Keep `web/` free of domain words: every label, question, site and result comes from the API. Sample data belongs in
  files whose name contains `mock`.

## Styling hooks
- Every screen root: `<section data-screen="start|scout|survey|brief|run">` (the run screen becomes `results` in the
  header dots once synthesis arrives; the screen root keeps `run`).
- Components: `data-component="<name>"` (set automatically from the element's first class; table below).
- Regions: `data-slot` (`agents`, `facts` on scout; `checkins`, `stages`, `choices` on run).
- States: `data-state` on tiles, pills, stages, check-in cards (values below). CSS classes mirror the states.
- Header progress dots: `#dots .dot` with `.done` / `.now`; six steps: start, scout, survey, brief, run, results.

## Screens

### 1. Goal (`data-screen="start"`)
| data-component | element | notes |
|---|---|---|
| `goal-screen` | `.start` wrapper | heading "What are you trying to do?" |
| `goal-input` | `textarea.goal-box` | Enter submits, Shift+Enter new line |
| `goal-example` | `button.example` | one per pack persona opening (from `GET /api/packs`); `.on` when picked; click fills the box |
Driven by: `GET /api/packs`. Go → `POST /api/session {goal, pack?}` → scout.

### 2. Scout (`data-screen="scout"`)
| data-component | notes |
|---|---|
| `scout-status` | spinner + "Looking around"; `.ok` + "Your questions are ready" before advancing |
| `stage` / `agent-tile` / `status-pill` | same tile component as the run (stage header hidden here) in `data-slot="agents"` |
| `scout-facts` | panel; list `data-slot="facts"` |
| `fact` | `li.fact-item`: `.fact-text` + `.src` (link to url when given) |
Driven by: scout run stream (`run.started`, `agent.*`, then `scout.done {facts}` fills facts). Polls
`GET /api/session/{id}/survey` every second; advances when `status: ready`.

### 3. Survey (`data-screen="survey"`)
| data-component | notes |
|---|---|
| `survey-screen` | two columns: questions, sidebar |
| `question-card` | `article.qcard`: `.qnum`, `h2` prompt, `.why` ("Why we ask: …"), widget. State class `.missing` flashes when a required pick is missing |
| `widget-this-or-that` / `option-card` | two cards; `.picked` |
| `widget-choice` / `option-button` | stacked; `.picked` |
| `widget-slider` | `.big-num` value (currency units prefix, others suffix in `small`), `input[type=range]`, `.range-ends` |
| `widget-rank` | `ol.rank li` draggable, up/down `.mv` buttons |
| `widget-toggle-set` / `toggle-chip` | chips `.on`; last chip `.none` = "None of these" |
| `widget-map-pin` | text input with pin icon, default prefilled (no map yet) |
| `widget-text` | textarea |
| `found-sidebar` | "What we found": `survey.grounded_in` as `fact` items; sticky |
Submit ("Play it back") → `POST /api/session/{id}/answers {answers:[{invitation_id, dimension, value}]}` → brief.

### 4. Brief (`data-screen="brief"`)
| data-component | notes |
|---|---|
| `brief-card` | eyebrow, `h1` headline, `.summary` |
| `brief-section` | `.pb-sec.<field>` for priorities (wide, numbered), deal_breakers, trade_offs, may_do_alone, must_ask_first; each `li` is contenteditable, `.edited` when changed, `.empty` placeholder |
Go → `POST /api/session/{id}/go {edits?}` → run.

### 5. Run (`data-screen="run"`)
| data-component | data-state | notes |
|---|---|---|
| `run-timer` | | elapsed m:ss |
| mode pill (`.pill.live` / `.pill.recorded` / `.pill.done`) | | "Live", "Recorded earlier today" (when `run.started.recorded`), "Finished" |
| `checkin-card` | `open` | in `data-slot="checkins"`; from `agent.ask` (source `gist` = the coordinator's check-in, no tile). `.cp-from`, `.cp-q`, options |
| `checkin-option` | | button; `.picked` after click → `POST /api/run/{run}/reply {source, text}` |
| `stage` | `pending` / `active` / `complete` | `data-stage=<name>`; `.stage-num`, `.stage-name`, `.stage-line`, `.stage-count` |
| `agent-tile` | `queued` / `working` / `asking` / `done` / `error` | `data-source`; `.tile-lens`, `.tile-site`, `.tile-step` (last step, `.flash` on update), `.tile-foot` (step count, "watch live" link when `view_url`) |
| `agent-shot` | | `.tile-shot` (`data-slot="shot"`) inside each tile: latest screenshot `img` (via `/api/shot?u=`), `hidden` until the first one arrives; updates from `shot`/`shots` on `agent.started`/`agent.step` and `findings[].shots` on `agent.answer` |
| `indicative-tag` | | `span.tag-indicative` "indicative" in the tile top (hidden unless the plan entry or `agent.started` has `indicative`); tile also gets `data-indicative="1"`. `.tile-lens` reads "Lens · Candidate" when `agent.started.candidate` is set |
| `status-pill` | same as tile | |

Events: `run.started` builds tiles from `plan` grouped by `stage`; `stage.started` → stage `active`; `agent.started` →
`working` (+ watch live); `agent.step` → last step + counter; `agent.ask` → `asking` + check-in card;
`agent.answer` → `done`; `agent.error` → `error`; `synthesis` → choices; `run.done` → stages `complete`, the grid folds into the summary line.

### 6. Choices (inside the run screen, `data-slot="choices"`)
| data-component | notes |
|---|---|
| `choices` | `section.results`: heading + `safety-note` ("Stopped before anything irreversible — nothing sent, nothing paid") |
| `choice-card` | `.rank-badge`, `.area`, `h3` title, `.price`, `.facts .fact` (key: value), "Why it fits you" `.reasons li` |
| `evidence-chip` (old) | under each reason (`synthesis.top[].evidence[i]` pairs with `reasons[i]`), "lens · source", linked, fact as tooltip; extra evidence in `.evidence.more` |
| `areas-table` | `areas[]`: name, summary, score bar (inside "Why these N areas?") |
| reasons (new shape) | `top[].reasons[]` may be `{text, brief_line, evidence[]}`: `li > .reason-text`, `.serves` ("serves: <brief_line>", `serves-tag`), `.evidence` with one `evidence-chip` per evidence item. Plain-string reasons still pair with `top[].evidence[i]` |
| `evidence-thumb` | `img.ev-thumb` at the start of an evidence chip when the evidence has `shot`; chip gets `data-indicative="1"` + an `indicative-tag` when the evidence (or its lens's tile) is indicative |
| `priority-table` | `.by-priority`: rows = areas, columns = keys of `areas[].by_priority` ("—" when missing); hidden when no area has any |
| `ruled-out` | `.ruled-out` (inside "Ruled out (n)"): `li` = `b` title, " — why", `.serves` "breaks: <brief_line>"; hidden when `ruled_out` is empty |

### 7. Act stage (inside the run screen, after the choices; only for packs with actions)
The stream stays open past `run.done` until `act.closed` when the run proposed actions.
| data-component | data-state | notes |
|---|---|---|
| `act-panel` | `open` / `closed` | `section.acts[data-slot="act"]`: eyebrow, `h2`, `.sub`, `.act-list` of cards; from `act.proposed` |
| `act-card` | `proposed` / `working` / `ready` / `sending` / `sent` / `done` / `declined` / `error` | `article[data-id][data-kind=calendar\|book]`: `h3` title, `.pill` (same state), `.act-detail`, `.act-body`, `.act-buttons` |
| `act-button` | | `button.act-btn[data-verb=approve\|decline\|send]`, plus `.primary` / `.ghost` / `.big` (Send). Proposed: Approve / Not now. Ready: Send / Don't send. Calls `POST /api/run/{run}/act/{id}/{verb}` |
| `act-slots` | | calendar cards: `ul > li.slot` labels from `calendar.slots`, `.act-note` for `note` |
| `act-step` | | book cards: latest live step (`agent.step` with `source` = action id), `.flash` on update |
| `act-shot` / `act-summary` | | at `act.ready`: the filled form (re-fetched every 3 s while waiting) and the summary |
| `act-sent` | | "Sent ✓" + `.act-confirmation` after `act.sent`; `.act-note` holds "Not sent" / "Done ✓" / the error |
| `act-fields` | | at `act.ready`: `table.act-fields` (`th` field, `td` value) of `fields` (field → value, personal details as "[you]"). The Send button reads "Press ‘<button>’ for me" when `button` is given |
| `act-needs-you` | | calendar card: `.act-needs` (`role=alert`, `.act-needs-icon` phone svg + `.act-needs-text`) from `calendar.needs_you {id, message}`; card gets `data-needs-you="1"`; removed when `calendar.slots` arrives. The calendar agent's `agent.step` (source `calendar`) fills the card's `act-step` line |

A booking agent may ask a question before its form is ready (`agent.ask` with `source` = action id): it shows as a normal `checkin-card` (answer → `POST /api/run/{run}/reply`) and the card's `act-step` reads "Waiting for you: …".

### Map question (`widget-map-pin`)
`div.map-wrap` holds `div.map[data-slot=map]` (Leaflet 1.9.4 from cdnjs, OpenStreetMap tiles with attribution, 320px tall; `.has-map` on the wrap once it loads) above the existing `label.place` text box. The map centres on the invitation's `default` (geocoded once via Nominatim), else its `lat`/`lng` (or `center: [lat, lng]`), else a whole-country view. Click or drag drops one pin; the box then shows a short reverse-geocoded label (debounced ≥1 s; all Nominatim calls are queued at ≤1/s). Typing + Enter moves the pin. The answer `value` is the label, or `{label, lat, lng}` once a pin is down. If Leaflet can't load, only the text box shows. Mock mode geocodes nothing over the network.

### Shortlist card (`choice-card`, rebuilt)
`article.rcard[data-rank=N]`: `.rc-media` (16:9) holds `img.rc-photo` (`choice-photo`) and the `rank-badge` over it. The photo tries a photo an agent reported for this pick (`top.photo`, `facts.photo`, or the finding with the same url) via `/api/photo`, then a screenshot of the pick's OWN page (evidence or finding whose url equals the pick's url) via `/api/shot`; responses that fail, aren't images or carry `X-Gist-Shot` are skipped. With nothing left the `img` is replaced by `.ph-none` (soft gradient, the title's first part, "Photo from the listing appears here"). Never a screenshot of a search page or another listing. `.rc-body`: `.price` (large), `.rc-where` (`.area`, `h3` title), `.glance` (`glance-row`, `data-slot=glance`) of `.glance-item` (`glance-item`, `data-key`, `data-kind`; `.g-icon` chosen by `kind` (money, count, minutes, rating, tenure, size, outdoor, bool, place; others get a dot), `.g-value`, `.g-label`; `.missing` + "Not found" for null; source in `title`, linked when `url`). A money item equal to the headline price is left out. Then `.rc-why` (`why-line`, the first reason with a `brief_line`, else the first reason), `details.rc-evidence` (`evidence-toggle`, "See the evidence (n)" → the reasons with their chips), and `.rc-actions`: `button.rc-cta` (`choice-cta`, hidden until `act.proposed`; labelled with that pick's action title up to the colon; scrolls to its act card and adds `.spotlight`) and `a.open` "See it on the site". Without `glance` the old fact chips show instead. Mock photos live in `web/mock-assets/`.

### Run view in steps (one job per screen)
The run screen (`data-screen="run"`) holds three `section.step` (`run-step`), only one visible at a time:
| data-screen | contents | moves on with |
|---|---|---|
| `agents` | run head, `.run-summary` (`run-summary`, `data-slot=summary`: "N agents · N sites · N steps — See the work", from `run.done.stats`; "See the work" un-hides the tile grid), the stages grid (hidden after `run.done`) | `button.step-next` (`next-button`) "See your shortlist →", shown once the run is done and the shortlist exists; auto-advances after 2.5 s unless the user has moved |
| `shortlist` | `button.step-back` (`back-link`), `section.results`: heading, the 3 `choice-card`s, `.more-row` (`data-slot=details`) of collapsed `details.more-detail` (`detail-toggle`): "Why these N areas?" (areas + priority tables), "Ruled out (n)", "Check before you commit (n)" (`synthesis.note` split into `ul.checks`) | "Next: <first booking action's title before the colon, lower-case> →", shown after `act.proposed` |
| `act` | back link, the act panel | — |
A card's `choice-cta` jumps to `act` and spotlights its action card. `.checkpoints` (check-ins) sit above all three steps, sticky at the top. The old stats strip and the side-by-side scoreboard are gone.

### Brief focus (`brief-focus`)
`brief.focus = {label, items, why, line, field}` renders above the brief sections as `.pb-focus`: `.focus-label` + `ul.focus-items[data-field=<field>]` of editable `li` chips, and `.focus-why` in small text. Edited chips get `.edited`; edits go in `POST /go` as `edits[<field>]` (a list), like the other brief lines.

### Next steps, as one flow (replaces the act-card grid above)
`section.acts[data-slot=act]` (`act-panel`), `.individual` when "Choose individually" is on:
- `.act-hero`: eyebrow, `h2` "<booking action title before the colon> for all N?", `.sub`, `button.act-all` (`approve-all`, `POST /api/run/{run}/act/approve_all`; falls back to one approve per action if that route fails), `button.act-choose` (`choose-individually`, reveals each card's Approve / Not now, which carry `.act-individual`).
- Calendar: `article.act-card.cal-row[data-kind=calendar]` (one slim row): `.cal-icon`, `.cal-title`, `.cal-status` ("Checking your calendar…", the latest step, then `.act-slots` = "Free:" + `.slot` chips + `.act-note`), the pill; `calendar.needs_you` adds a full-width centred `.act-needs` (`act-needs-you`) until the slots arrive.
- One `article.act-card.book` per pick, three columns: `.ac-pick` (`img.ac-thumb` with the same photo → screenshot → placeholder chain as the shortlist, `.ac-price`, `h3`, `.act-detail` area), `.ac-middle` (pill + `.act-step` live line; `.ac-mail` (`message-preview`): `.ac-to` "To: <to>", `blockquote.ac-message`, `.ac-details` from `act.ready.details` ([{label, value}] → "First name · Last name · Email · Phone — your details"; values are masked); falls back to the `fields` table without booleans; the agent's raw `summary` is not shown; then `.act-buttons`), `.ac-shotbox` (`form-shot`: the live `img.act-shot`, click → `.zoom` overlay).
- Pill text: waiting → filling the form → ready to send → sending → sent ✓ / not sent / didn't work. Send button: "Send to <to>" (or "Send"), plus "Don't send". After Send: "Sent at HH:MM", "Sent ✓" + `.act-confirmation`.
- `.act-done` (`act-summary-line`): "N requests sent, M not sent." once every booking is settled.

### Goal examples and the agent's plan
- Start: example chips come from `GET /api/examples` (strings, up to 3); clicking one fills the box. Falls back to the pack openings from `/api/packs` on older servers. `?pack=` still works but isn't needed.
- Scout: `plan.ready {title, lenses:[{lens, name, url}], questions, actions}` renders `article.plan-card` (`plan-card`, in `data-slot=plan` at the top of the scout screen): eyebrow "Here's how I'll tackle this", `h2` title, `ol.plan-lenses` (lens + linked site name), `.plan-q` "Then I'll ask you N quick questions" (`questions` may be a number or a list), `.plan-acts` "And when you're happy, I can:" + list. The survey waits about 4.5 s after the plan appears so it can be read.
- Any generated pack renders: stage names, glance kinds and act titles all come from the data. `web/mock-shoe.js` is a second mock journey (no areas, no calendar, no photos) used when the mock goal mentions shoes.
### Widget kit (`web/widgets.js`)
More ways to answer, chosen by the engine per question via the invitation's `widget`. `widgets.js` exports one render
function per widget and a `WIDGETS` registry; `buildWidget` in `app.js` asks the registry first, then the built-ins; an
unknown widget (or one that throws) falls back to `text`. Each root is `div.wk` with `data-component="widget-<name>"`.
Try them all offline: `?mock=1&kit`.
| widget | data-component | data-state | params | value |
|---|---|---|---|---|
| `dial` | `widget-dial` | `idle` / `dragging` | min, max, step, unit, default | number |
| `range` | `widget-range` | `idle` / `dragging` / `collapsed` | min, max, step, unit, default `{min,max}` or `[a,b]`, low_label, high_label, plain | `{min, max}` |
| `budget_band` | `widget-budget-band` | same as range | min, max, step, unit, default `{comfort, stretch}` or a number, comfortable_label, stretch_label | `{comfort, stretch}` |
| `scale` | `widget-scale` | `empty` / `set` | low_label, high_label, default | 1–5 (null if untouched) |
| `tristate` | `widget-tristate` | chips: `none` / `must` / `nice` / `no` | options, default `{option: state}` | `{option: "must"\|"nice"\|"no"}` (untouched options left out) |
| `points` | `widget-points` | `empty` / `partial` / `full` | options, total (100), step (5), default `{option: n}` | `{option: points}`, always summing to total (unspent points shared out in proportion, evenly if none) |
| `swipe` | `widget-swipe` | `deciding` / `done`; card `data-lean` while dragging | examples `[{title, subtitle?, image?}]` or strings (falls back to options) | `{example title: "yes"\|"maybe"\|"no"}` (decided cards only) |
| `stepper` | `widget-stepper` | `min` / `mid` / `max` | min, max, step, unit, default | number |
| `map_radius` | `widget-map-radius` | `no-pin` / `pinned` | default (place text), lat/lng or center, min/max/step minutes, default_minutes | `{place, minutes}`: place is `{label, lat, lng}` once pinned, else the typed text; circle radius ≈ 1 km per 2.5 min, labelled "rough" |
Parts: dial `.dial-face` (role slider; drag, wheel, arrows, PgUp/PgDn, start/end keys), `.dial-num`; tracks `.tk-thumb.lo/.hi/.comfy/.stretch` (role slider), `.tk-fill`, `.tk-fade` (the faded stretch band), `.tk-read`; scale `.sc-dot` (radio, 1–5 keys); tristate `.tri-chip` cycles on tap, `.tri-legend`; points `.pt-bar .pt-seg`, `.pt-left`, `.pt-row` (− slider +); swipe `.sw-stack` (←/→/↓ keys), `.sw-card`, `.sw-btn.yes/.maybe/.no`, `.sw-summary`; stepper `.st-btn`, `.st-num` (spinbutton); map `.mr-row` slider + `.mr-km`.


### Planner sessions, repeated synthesis, checkout
- `POST /api/session` → `{planning: true}`: the scout stream stays open past `scout.done` until `plan.ready`; the status reads "Planning how to tackle this", the plan card appears, then "Writing your questions", and the survey only follows the plan. `plan.ready.planned === false` adds `.plan-note`. Action titles holding a template (`"…: {title}"`) show only the part before the colon.
- `synthesis` may come more than once: the last one wins and the cards re-render in place (photos can appear); next-step buttons and act thumbnails follow. `synthesis.checked` (urls or titles) puts `.rc-checked` (`checked-badge`) "✓ Checked on the page" on those cards.
- Act kind `checkout` (`article.act-card.book.checkout`): `act.ready {kind:"checkout", item, variant, total, delivery_date, returns, shop, button, pay, handoff_url, max_spend, shot}` fills `.co-summary` (`order-summary`: `.co-item`, `.co-total`, `.co-row` Delivery / Returns / From, `.co-limit`) beside the live checkout shot. `pay: true` → "Pay <total>" (`data-verb=send`) + "Don't buy", `.co-hint` "Holo will press “<button>”". `pay: false` → `a.act-handoff` (`pay-on-shop`) "Pay on <shop> →" to `handoff_url` (also from `act.done.handoff_url`), state `handoff`. `act.needs_you {id, message}` shows a big `.act-needs` on that card. `act.sent {order, confirmation, paid}` → "Ordered ✓ <order>". `act.error` starting "stopped before…" is a calm `.act-calm` note, not an error. Pill words: waiting → going to checkout → ready to pay → paying → ordered ✓ / not bought / stopped / ready for you to pay.

### Privacy mode (default on; `?privacy=0` turns it off)
- Act-stage screenshots (booking and checkout forms) render inside `.private-shot[data-private=1]`: the `img` blurred 14px and scaled up, plus a `.private-label` "Hidden for privacy"; no zoom, no reveal. Research tiles stay clear.
- `act.ready.details` show labels with "••••" ("First name •••• · Email •••• — your details"); `[you]` / `[card]` tokens in messages, steps, check-in questions, checkout rows and confirmations become "••••"; the `fields` fallback table shows "••••" values. The recipient (`to`) stays.
- Calendar: the row shows "Checking your calendar…" instead of the agent's step text, and only the free-slot chips.
- No "watch live" link for act-stage agents (the platform view is unblurred). Checkout shows item, variant, total, delivery date, returns and shop only.
- The run head shows a `.pill.privacy` "Privacy on".

### Voice (`web/voice.js`)
Shown only when `GET /api/health` says `voice: "on"` (the server has an ElevenLabs key); otherwise nothing renders. Offline: `?mock=1&voice` (canned transcript, a short tone instead of speech).
| data-component | data-state | notes |
|---|---|---|
| `voice-mic` | `idle` / `listening` / `working` / `error` | `button.mic-btn` inside `.goal-wrap` (which gets `.has-mic`): `.mic-icon`, `.mic-label`, `.mic-time` (m:ss while listening). Hold to talk (release stops), or tap to start and tap to stop; Space/Enter toggles. Stops itself after 60 s. The transcript is appended to the goal box (which flashes `.voiced`) for editing; nothing is submitted. `POST /api/voice/stt` with the raw audio blob → `{text}` |
| `voice-speak` | `idle` / `loading` / `playing` | `button.speak-btn` beside the brief headline in `.pb-head`; reads the headline aloud via `POST /api/voice/tts {text}` → audio/mpeg; click again to stop. The server refuses text holding personal details (422) |
The microphone needs a secure page: `localhost` or https.

### Memory ("Gist remembers you"; everything below is absent when memory is off)
- Scout: `memory.recalled {facts}` → `article.memory-card` (`memory-card`, `data-slot=memory`, above the plan card): "Gist remembers you" + the facts.
- Survey: a question with `remembered` gets `span.remembered-tag` (`remembered-tag`) "Remembered" above its prompt; its why text already says what was remembered. It stays pre-filled and editable.
- Brief: `brief.remembered` → `.pb-remembered` (`brief-remembered`, `data-slot=remembered`): one `li` per line with a `button.rm-remove` (× / Undo, `li.removed` strikes it through). On Go, the kept lines go as `edits.remembered`.

### Timing (`widget-when`) and short text
- `when`: `div.wk.when` (`data-state` `empty` / `set`): `.when-chips` of `button.when-chip` (radio; `.on`; tap again to clear) from the invitation's `options`, else As soon as possible · Within a month · 1–3 months · 3–6 months · Flexible; then `label.when-date` (`.set` when filled) with "or pick a date", `input.when-date-input[type=date]` (no past dates) and a `.when-clear` ×. Value `{choice, date?}` (date `yyyy-mm-dd`; a date alone sends choice "By a date"); null when untouched.
- `text`: one line by default, `div.line-wrap` (`widget-text`) with `input.line-input` and, when the invitation has `examples` or `options`, `.line-chips` of `button.line-chip` that fill the line (`.on` when it matches). The big `textarea` only when `long: true` or the prompt asks for a description (describe, tell us, anything else, in your own words, explain, why…). Value: the string.

### Next steps, one decision per pick (replaces "Approve all")
No approve-all and no "choose individually": the hero reads "Which should we go ahead with?" with "<action>, one at a time." leading the line below (one pick: "<action>?"). The calendar row starts on its own ("Checking your calendar…", pill "checking", then the free-slot chips; no Approve / Skip). Each pick's card has its own Approve / Not now → form filled (screenshot blurred in privacy mode) → its own Send / Don't send. Nothing sends without that card's taps.

Update (owner): "Approve all" is back. With 2+ requests the hero reads "<action> for all N?" with `button.act-all` (`approve-all`), which POSTs `/act/{id}/approve` for each request still waiting (never the calendar, never Send; the server's approve_all route is gone) and hides once none is waiting. Each card keeps its own Approve / Not now and always stops at its own Send. The calendar row has no buttons and runs by itself. `plan.ready.built_on` (titles) adds `p.plan-built-on` (`built-on`) "Built on a past journey: …" to the plan card.
