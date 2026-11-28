// Offline UI fixture for ?mock=1 (dev only). Carries sample pack data on purpose;
// the client itself stays domain-free.
import { shoeData } from './mock-shoe.js';

export function createMock(qs) {
  const packs = [
    { name: 'car', title: 'Find a car', goal: 'Buy a reliable family car that fits how you actually drive.',
      persona: { name: 'Sam and Priya', situation: 'Twins due in spring, long motorway trips to see family, around £18k.', opening: 'We need a bigger car before the twins arrive, and we have no idea where to start.' } },
    { name: 'trip', title: 'Plan a trip', goal: 'A week away that suits everyone.', persona: { name: 'Alex', situation: 'Two kids, one week in August.', opening: 'We want a holiday that is actually restful.' } },
  ];
  const invs = [
    { id: 'q1', widget: 'map_pin', dimension: 'base', prompt: 'Where do you usually set off from?', why: 'Distances to dealers are measured from here.', default: 'Leeds city centre', lat: 53.7955, lng: -1.5479 },
    { id: 'q2', widget: 'slider', dimension: 'budget', prompt: 'Where does the budget really top out?', why: 'We search a little under it and flag anything worth the stretch.', min: 8000, max: 35000, step: 500, unit: '£', default: 18000 },
    { id: 'q3', widget: 'this_or_that', dimension: 'body', prompt: 'If you can only have one, which wins?', why: 'This decides which listings we keep when the budget gets tight.', options: ['A huge boot', 'Seven seats'] },
    { id: 'q4', widget: 'slider', dimension: 'drive', prompt: 'How long is the longest regular drive?', why: 'Comfort and economy matter more on long runs.', min: 10, max: 240, step: 10, unit: 'min', default: 90 },
    { id: 'q5', widget: 'rank', dimension: 'priorities', prompt: 'Drag these into your order.', why: 'When options conflict, this is how we break the tie.', options: ['Safety rating', 'Running costs', 'Boot space', 'Reliability', 'Low mileage'] },
    { id: 'q6', widget: 'toggle_set', dimension: 'deal_breakers', prompt: 'Any of these you’d love, or rule out?', why: 'Hard nos are filtered out before you ever see a listing.', options: ['Manual gearbox', 'Over 80k miles', 'Diesel', 'Private seller', 'No service history'] },
    { id: 'q7', widget: 'choice', dimension: 'age', prompt: 'How new does it need to be?', why: 'Age trades off against price and warranty.', options: ['Under 3 years', 'Under 6 years', "Doesn't matter"] },
    { id: 'q7b', widget: 'text', dimension: 'must_have', prompt: 'Anything it must have?', why: 'We check every listing against these.', examples: ['Isofix points', 'Parking sensors', 'Heated seats', 'Apple CarPlay'] },
    { id: 'q8', widget: 'text', dimension: 'other', prompt: 'Anything else we should know?', why: 'The small things often decide it.' },
  ];
  // ?mock=1&kit swaps in a survey that shows every widget in the kit (web/widgets.js).
  const card = (label, hue) => 'data:image/svg+xml;utf8,' + encodeURIComponent(
    `<svg xmlns="http://www.w3.org/2000/svg" width="480" height="300"><defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="hsl(${hue},55%,78%)"/><stop offset="1" stop-color="hsl(${hue + 30},45%,52%)"/></linearGradient></defs>` +
    `<rect width="480" height="300" fill="url(#g)"/><circle cx="380" cy="70" r="42" fill="hsla(${hue},80%,96%,.6)"/><rect x="40" y="190" width="240" height="70" rx="12" fill="hsla(0,0%,100%,.45)"/>` +
    `<text x="56" y="235" font-family="sans-serif" font-size="26" fill="hsl(${hue},40%,22%)">${label}</text></svg>`);
  const kitInvs = [
    { id: 'k1', widget: 'swipe', dimension: 'style', prompt: 'Quick gut check: would you go for these?', why: 'Real examples tell us more than adjectives.',
      examples: [{ title: '2021 Skoda Octavia Estate', subtitle: '£17,495 · 31k miles · Harrogate', image: card('Estate', 200) },
        { title: '2020 Toyota Corolla Touring', subtitle: '£16,950 · hybrid · Wakefield', image: card('Hybrid', 140) },
        { title: '2019 Kia Sorento', subtitle: '£18,200 · seven seats · Bradford', image: card('7 seats', 30) },
        { title: '2022 Dacia Jogger', subtitle: '£15,400 · seven seats · Leeds', image: card('Budget', 280) }] },
    { id: 'k2', widget: 'budget_band', dimension: 'budget', prompt: 'What feels comfortable, and how far would you stretch?', why: 'We search at the comfortable figure and flag anything worth the stretch.', min: 8000, max: 35000, step: 500, unit: '£', default: { comfort: 16000, stretch: 19500 } },
    { id: 'k3', widget: 'dial', dimension: 'drive', prompt: 'How long is the longest regular drive?', why: 'Comfort and economy matter more on long runs.', min: 10, max: 240, step: 10, unit: 'min', default: 90 },
    { id: 'k4', widget: 'range', dimension: 'age', prompt: 'Which model years are in play?', why: 'Newer costs more; older risks more repairs.', min: 2012, max: 2025, step: 1, default: { min: 2018, max: 2023 } },
    { id: 'k5', widget: 'scale', dimension: 'boot', prompt: 'How much do you care about boot space?', why: 'Decides whether we drop smaller hatchbacks.', low_label: 'Barely', high_label: 'Dealbreaker' },
    { id: 'k6', widget: 'tristate', dimension: 'features', prompt: 'Sort these: must-have, nice-to-have, or no thanks?', why: 'Must-haves filter; nice-to-haves only rank.', options: ['Automatic', 'Heated seats', 'Apple CarPlay', 'Tow bar', 'Diesel', 'Panoramic roof'], default: { Automatic: 'must', 'Heated seats': 'nice', Diesel: 'no' } },
    { id: 'k7', widget: 'points', dimension: 'weights', prompt: 'Share 100 points across what matters.', why: 'Points show how much more one thing matters than another.', total: 100, options: ['Safety', 'Running costs', 'Space', 'Reliability'], default: { Safety: 35, 'Running costs': 20, Space: 25 } },
    { id: 'k8', widget: 'stepper', dimension: 'seats', prompt: 'How many people ride along most weeks?', why: 'Seat count decides five versus seven seaters.', min: 1, max: 9, default: 4, unit: 'people' },
    { id: 'k9', widget: 'map_radius', dimension: 'reach', prompt: 'Where from, and how far would you travel to view one?', why: 'Listings outside this circle are left out.', default: 'Leeds city centre', lat: 53.7955, lng: -1.5479, min: 5, max: 90, step: 5, default_minutes: 30 },
    { id: 'k11', widget: 'when', dimension: 'timing', prompt: 'Roughly when do you need it?', why: 'Timing decides which listings are worth chasing.' },
    { id: 'k12', widget: 'text', dimension: 'colour', prompt: 'Any colour you’d rule out?', why: 'Quick filter.', examples: ['No preference', 'Nothing bright', 'Not white'] },
    { id: 'k13', widget: 'text', dimension: 'name', prompt: 'What should we call this search?', why: 'A short answer gets a short box.' },
    { id: 'k14', widget: 'tradeoff', dimension: 'feel', prompt: 'Comfort on long runs, or fun to drive: how far do you lean?', why: 'Both matter; this says how much to give up of one for the other.', options: ['Comfort on long runs', 'Fun to drive'] },
    { id: 'k15', widget: 'flex', dimension: 'give', prompt: 'Which of these are fixed, and which can bend?', why: 'Agents hold the fixed ones exactly and only stretch the others for a clearly better option.', options: ['Budget', 'How far you’d travel', 'Timing'], targets: ['budget', 'reach', 'timing'] },
    { id: 'k10', widget: 'sparkles', dimension: 'other', prompt: 'An unknown widget falls back to a text box.', why: 'The engine may invent one; the page never breaks.' },
  ];
  if (qs.has('kit')) invs.splice(0, invs.length, ...kitInvs);
  // ?mock=1&memory: what memory would bring back for a returning person.
  const MEM = qs.has('memory');
  const memFacts = ['You were looking for: a family car before the twins arrive.', 'A hard no: over 60,000 miles.', 'A trade-off you make: a huge boot beats seven seats.'];
  const withMemory = (pb) => (MEM ? { ...pb, remembered: memFacts.map((f) => 'Remembered from last time: ' + f) } : pb);
  const memInvs = (list) => (MEM ? list.map((q, k) => (k === 1 ? { ...q, remembered: memFacts[1], why: 'Remembered from last time: ' + memFacts[1] + ' ' + (q.why || '') } : q)) : list);
  let i = 0;
  const waiters = {};
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const fast = qs.has('fast');
  const T = (ms) => (fast ? ms / 20 : ms);

  const plan = [
    { source: 'safety', lens: 'Safety', name: 'Euro NCAP ratings', url: 'https://www.euroncap.com/', stage: 'research' },
    { source: 'costs', lens: 'Running costs', name: 'Fuel economy and tax bands (gov.uk)', url: 'https://www.gov.uk/', stage: 'research' },
    { source: 'reliability', lens: 'Reliability', name: 'Owner reliability surveys', url: 'https://www.whatcar.com/', stage: 'research', indicative: true },
    { source: 'reviews', lens: 'Reviews', name: 'Independent road tests', url: 'https://www.autoexpress.co.uk/', stage: 'research' },
    { source: 'listings', lens: 'Cars for sale', name: 'AutoTrader', url: 'https://www.autotrader.co.uk/', stage: 'listing' },
    { source: 'dealers', lens: 'Dealers', name: 'Dealer reviews', url: 'https://www.google.com/maps', stage: 'listing', indicative: true },
    { source: 'check', lens: 'Test drive', name: 'The listing page', url: '{listing_url}', stage: 'check' },
  ];
  const steps = {
    safety: ['Dismissed the cookie banner', 'Searched for family estates 2019–2023', 'Reading the adult occupant scores', 'Comparing child occupant protection'],
    costs: ['Opened the fuel economy tool', 'Looking up the Skoda Octavia Estate', 'Noting tax band and mpg', 'Checking the Toyota Corolla Touring'],
    reliability: ['Opened the reliability index', 'Filtering to estates', 'Reading owner-reported faults'],
    reviews: ['Searched for long-term tests', 'Reading the boot space measurements', 'Noting motorway refinement comments', 'Cross-checking with a second review'],
    listings: ['Searching within 40 miles of Leeds', 'Filtering automatic, under 80k miles', 'Sorting by price', 'Opening the first listing', 'Saving 6 matches'],
    dealers: ['Looking up the three dealers', 'Reading recent reviews', 'Scoring after-sales comments'],
    check: ['Opened the listing', 'Confirmed mileage and MOT history', 'Drafted a test drive request (not sent)'],
  };

  // Fake agent screenshots as inline SVG, so ?mock=1 needs no backend.
  const shot = (title, line, hue) => 'data:image/svg+xml;utf8,' + encodeURIComponent(
    `<svg xmlns="http://www.w3.org/2000/svg" width="640" height="400"><rect width="640" height="400" fill="hsl(${hue},40%,94%)"/>` +
    `<rect width="640" height="48" fill="hsl(${hue},45%,40%)"/><text x="20" y="31" font-family="sans-serif" font-size="20" fill="#fff">${title}</text>` +
    `<rect x="20" y="80" width="380" height="18" rx="4" fill="hsl(${hue},20%,80%)"/><rect x="20" y="112" width="520" height="12" rx="4" fill="hsl(${hue},15%,85%)"/>` +
    `<rect x="20" y="136" width="460" height="12" rx="4" fill="hsl(${hue},15%,85%)"/><rect x="20" y="180" width="180" height="120" rx="6" fill="hsl(${hue},25%,82%)"/>` +
    `<rect x="220" y="180" width="180" height="120" rx="6" fill="hsl(${hue},25%,82%)"/><rect x="420" y="180" width="180" height="120" rx="6" fill="hsl(${hue},25%,82%)"/>` +
    `<text x="20" y="350" font-family="sans-serif" font-size="18" fill="#333">${line.replace(/[<&]/g, '')}</text></svg>`);
  const hues = { safety: 210, costs: 140, reliability: 30, reviews: 280, listings: 0, dealers: 180, check: 60 };
  const candOf = { dealers: 'Harrogate' };
  let D = null;   // the dataset in use (car by default, shoe when the goal is about shoes)
  const sh = (src, i) => { const d = D || { plan, steps, hues }; return shot(d.plan.find((p) => p.source === src)?.name || src, (d.steps[src] || [])[i] || '', d.hues[src] ?? 200); };

  const carSynth = {
      top: [
        { title: '2021 Skoda Octavia Estate SE L', price: 17495, area: 'Harrogate', url: 'https://example.com/1', photo: '/web/mock-assets/pick-1.svg',
          glance: [{ key: 'price', label: 'Asking price', value: '£17,495', kind: 'money', source: 'AutoTrader', url: 'https://www.autotrader.co.uk/' },
            { key: 'mileage', label: 'Mileage', value: '31,200', kind: 'count', source: 'AutoTrader', url: 'https://www.autotrader.co.uk/' },
            { key: 'safety', label: 'Safety rating', value: '5 stars', kind: 'rating', source: 'Euro NCAP', url: 'https://www.euroncap.com/' },
            { key: 'drive', label: 'Drive from Leeds', value: 25, kind: 'minutes', source: 'Google Maps', url: 'https://www.google.com/maps' },
            { key: 'isofix', label: 'Two ISOFIX points', value: 'Yes', kind: 'yesno', source: 'Euro NCAP' },
            { key: 'history', label: 'Service history', value: 'Full', kind: 'text', source: 'AutoTrader' }], facts: { price: '£17,495', mileage: '31,200', gearbox: 'Automatic', boot_litres: 640, owners: 1 },
          reasons: [
            { text: 'Biggest boot in budget, room for two prams', brief_line: 'Boot space', evidence: [{ lens: 'Reviews', fact: '640 litre boot', source: 'Auto Express', url: 'https://www.autoexpress.co.uk/', shot: sh('reviews', 1) }] },
            { text: 'Five-star safety, top of your list', brief_line: 'Safety rating', evidence: [{ lens: 'Safety', fact: 'Five stars, 92% adult occupant', source: 'Euro NCAP', url: 'https://www.euroncap.com/', shot: sh('safety', 2) }] },
            { text: 'Dealer 25 min from Leeds with strong reviews', brief_line: 'No: Private seller', evidence: [{ lens: 'Dealers', fact: '4.8 stars from 210 reviews', source: 'Google Maps', url: 'https://www.google.com/maps', shot: sh('dealers', 1) }, { lens: 'Cars for sale', fact: 'Sold by a franchised dealer', source: 'AutoTrader', url: 'https://www.autotrader.co.uk/', shot: sh('listings', 3) }] },
          ], },
        { title: '2020 Toyota Corolla Touring Sports Hybrid', price: 16950, area: 'Wakefield', url: 'https://example.com/2', photo: '/web/mock-assets/pick-2.svg',
          glance: [{ key: 'price', label: 'Asking price', value: '£16,950', kind: 'money', source: 'AutoTrader' },
            { key: 'mileage', label: 'Mileage', value: '42,800', kind: 'count', source: 'AutoTrader' },
            { key: 'safety', label: 'Safety rating', value: '5 stars', kind: 'rating', source: 'Euro NCAP', url: '' },
            { key: 'drive', label: 'Drive from Leeds', value: 20, kind: 'minutes', source: 'Google Maps' },
            { key: 'isofix', label: 'Two ISOFIX points', value: 'Yes', kind: 'yesno', source: 'Euro NCAP' },
            { key: 'history', label: 'Service history', value: null, kind: 'text', source: 'AutoTrader' }], facts: { mileage: '42,800', gearbox: 'Automatic', mpg: 58 },
          reasons: [
            { text: 'Lowest running costs on long trips', brief_line: 'Running costs', evidence: [{ lens: 'Running costs', fact: '58 mpg, £180 a year tax', source: 'gov.uk', url: 'https://www.gov.uk/', shot: sh('costs', 2) }] },
            { text: 'Most reliable model we found', brief_line: 'Reliability', evidence: [{ lens: 'Reliability', fact: 'Top of owner satisfaction', source: 'What Car?', url: 'https://www.whatcar.com/', shot: sh('reliability', 1) }] },
            { text: 'Under budget by £1,050', brief_line: 'Budget: £18,000', evidence: [{ lens: 'Cars for sale', fact: 'Listed at £16,950', source: 'AutoTrader', url: 'https://www.autotrader.co.uk/' }] },
          ] },
        { title: '2019 Volkswagen Golf Estate Life', price: 15800, area: 'Bradford', url: 'https://example.com/3', photo: '/web/mock-assets/pick-3.svg',
          glance: [{ key: 'price', label: 'Asking price', value: '£15,800', kind: 'money', source: 'AutoTrader' },
            { key: 'mileage', label: 'Mileage', value: '55,100', kind: 'count', source: 'AutoTrader' },
            { key: 'safety', label: 'Safety rating', value: '5 stars', kind: 'rating', source: 'Euro NCAP', url: '' },
            { key: 'drive', label: 'Drive from Leeds', value: 15, kind: 'minutes', source: 'Google Maps' },
            { key: 'isofix', label: 'Two ISOFIX points', value: 'Yes', kind: 'yesno', source: 'Euro NCAP' },
            { key: 'history', label: 'Service history', value: 'Full', kind: 'text', source: 'AutoTrader' }], facts: { mileage: '55,100', gearbox: 'Automatic', owners: 2 },
          reasons: ['Full service history, as you asked', 'Quiet on the motorway per two reviews'],
          evidence: [{ lens: 'Cars for sale', fact: 'Full dealer history listed', source: 'AutoTrader', url: 'https://www.autotrader.co.uk/' }, { lens: 'Reviews', fact: 'Quiet cabin at 70 mph', source: 'Auto Express', url: 'https://www.autoexpress.co.uk/' }, { lens: 'Safety', fact: 'Five stars (2019)', source: 'Euro NCAP', url: 'https://www.euroncap.com/' }] },
      ],
      areas: [
        { name: 'Harrogate', summary: 'Two strong dealers, fewest listings', score: 8.4, by_priority: { 'Safety rating': 9, 'Boot space': 8, 'Running costs': 7 } },
        { name: 'Wakefield', summary: 'Most choice, mixed dealer reviews', score: 7.6, by_priority: { 'Safety rating': 8, 'Boot space': 7, 'Running costs': 8 } },
        { name: 'Bradford', summary: 'Cheapest, longer to reach', score: 6.9, by_priority: { 'Safety rating': 7, 'Boot space': 6 } },
      ],
      ruled_out: [
        { title: '2018 Ford S-Max Titanium', why: '£21,400 is over your limit of £18,000', brief_line: 'Budget: no more than £18,000' },
        { title: '2019 Kia Ceed Sportswagon', why: 'Hard no: Manual gearbox', brief_line: 'No: Manual gearbox' },
      ],
      note: 'Ranked against your brief.', headline: 'Three five-star automatic estates under £18k, all within half an hour of Leeds.', caveats: ['Ask each seller for the full MOT history', 'Check the cambelt was changed on schedule', 'Confirm the tyres are a matching set'],
    };
  const car = {
    invs, plan, steps, hues, candOf, synth: carSynth, actions: [
      { id: 'calendar', kind: 'calendar', title: 'Find times that work for you', detail: '' },
      { id: 'book-1', kind: 'book', title: 'Ask for a test drive: 2021 Skoda Octavia Estate SE L', detail: '£17,495 · Harrogate' },
      { id: 'book-2', kind: 'book', title: 'Ask for a test drive: 2020 Toyota Corolla Touring', detail: '£16,950 · Wakefield' },
      { id: 'book-3', kind: 'book', title: 'Ask for a test drive: 2019 Volkswagen Golf Estate', detail: '£15,800 · Bradford' },
    ],
    failSource: 'reliability', sites: 4,
    ask: { question: 'The only seven-seater in budget has 92k miles. Stretch the mileage or the budget?', options: ['Stretch the mileage', 'Stretch the budget to £20k', 'Drop seven seats'],
      recommended: 0, wait: 90,
      consequences: ['We keep it and allow up to 92k miles.', 'We look at seven-seaters up to £20k.', 'We stop looking for seven seats.'],
      clash: { label: 'Mileage', limit: '80k miles', found: '92k miles', candidate: 'the seven-seater' },
      evidence: { source: 'listings', site: 'AutoTrader', lens: 'Cars for sale', text: '2018 Skoda Kodiaq 7-seat, £17,400, 92,000 miles' } },
    to: (id) => (id === 'book-1' ? 'Harrogate Motors' : 'Wakefield Car Centre'),
    message: 'Hello, we are interested in this car and would like to arrange a test drive. We are free on Tue 1 Dec at 18:00 or Thu 3 Dec at 18:30. Could you confirm one of those times? Thanks.',
    confirmation: 'Thanks, the dealer will be in touch within one working day.',
    planReady: { title: 'Find a reliable family car', lenses: plan.slice(0, 6).map(({ lens, name, url }) => ({ lens, name, url })), questions: invs.length, actions: ['Check your calendar for free times', 'Ask the top 3 sellers for a test drive'] },
  };
  D = car;
  const datasets = { car, shoe: shoeData };

  // Act stage: each action waits for Approve, a booking then waits for Send. mock.act() resolves the waits.
  const acts = {};
  const form = (title) => shot(title, 'Message drafted, waiting for Send', 15);
  async function actScript(runId, e) {
    const actions = D.actions;
    await sleep(T(400));
    e('act.proposed', { actions });
    const wait = (key) => new Promise((r) => { acts[runId + key] = r; });
    await Promise.all(actions.map(async (a) => {
      const verb = a.kind === 'calendar' ? 'approve' : await wait(a.id);   // the calendar starts on its own
      if (verb === 'decline') { e('act.declined', { id: a.id }); return; }
      e('act.approved', { id: a.id });
      if (a.kind === 'calendar') {
        e('agent.step', { source: a.id, text: 'Opening your calendar' });
        e('calendar.needs_you', { id: a.id, message: 'Tap Yes on your phone to let Holo read your calendar' });
        await sleep(T(2500));
        e('agent.step', { source: a.id, text: 'Reading this week' });
        e('calendar.slots', { slots: [{ label: 'Tue 1 Dec 18:00' }, { label: 'Thu 3 Dec 18:30' }, { label: 'Sat 5 Dec 11:00' }], source: 'profile', note: 'Using your usual free times' });
        await sleep(T(400)); e('act.done', { id: a.id }); return;
      }
      if (a.kind === 'checkout') { await checkoutScript(runId, e, a, wait); return; }
      e('agent.started', { source: a.id, view_url: 'https://example.com/live/' + a.id });
      for (const t of ['Opened the listing', 'Found the contact form']) { await sleep(T(700)); e('agent.step', { source: a.id, text: t }); }
      if (a.id === 'book-1') {
        e('agent.ask', { source: a.id, question: 'The form asks for a preferred contact method. Which one?', options: ['Email', 'Phone'] });
        await new Promise((r) => { waiters[runId + a.id] = r; setTimeout(r, qs.has('noask') ? 300 : 90000); });
        e('agent.step', { source: a.id, text: 'You answered: Email' });
      }
      for (const t of ['Filled in your name and the times', 'Stopped before Send']) { await sleep(T(700)); e('agent.step', { source: a.id, text: t }); }
      e('act.ready', { id: a.id, shot: form(a.title), summary: 'Asks to view on Tue 1 Dec 18:00 or Thu 3 Dec 12:30; your name, email and phone are filled in.', button: 'Send message',
        to: D.to(a.id), message: D.message,
        details: [{ label: 'First name', value: '[you]' }, { label: 'Last name', value: '[you]' }, { label: 'Email', value: '[you]' }, { label: 'Phone', value: '[you]' }], fields: { name: '[you]', email: '[you]', phone: '[you]', message: 'Could we arrange a test drive on Tue 1 Dec 18:00 or Thu 3 Dec 12:30?' } });
      const v2 = await wait(a.id);
      if (v2 !== 'send') { e('act.declined', { id: a.id }); return; }
      await sleep(T(900));
      e('act.sent', { id: a.id, sent_at: new Date().toISOString(), confirmation: D.confirmation });
      e('act.done', { id: a.id });
    }));
    e('act.closed', {});
  }

  async function checkoutScript(runId, e, a, wait) {
    const co = (D.checkout || {})[a.id] || {};
    e('agent.started', { source: a.id, view_url: 'https://example.com/live/' + a.id });
    for (const t of ['Opened the product page', 'Picked size UK 9', 'Added to basket', 'Went to checkout', 'Filled in delivery: [you]']) { await sleep(T(600)); e('agent.step', { source: a.id, text: t }); }
    if (co.error) { e('act.error', { id: a.id, error: co.error }); return; }
    e('act.ready', { id: a.id, kind: 'checkout', shot: shot(co.shop || 'Checkout', `Total ${co.total} · Card: [card]`, 120), ...co });
    if (!co.pay) { await sleep(T(300)); e('act.done', { id: a.id, handoff_url: co.handoff_url }); return; }
    const v = await wait(a.id);
    if (v !== 'send') { e('act.declined', { id: a.id }); return; }
    await sleep(T(600));
    e('act.needs_you', { id: a.id, message: 'Approve the payment in your banking app' });
    await sleep(T(2500));
    e('act.sent', { id: a.id, sent_at: new Date().toISOString(), paid: true, ...(D.order || {}) });
    e('act.done', { id: a.id });
  }

  async function runScript(runId, emit, recorded) {
    const t = () => Date.now() / 1000;
    const e = (type, data) => emit({ t: t(), run: runId, type, data });
    e('run.started', { plan: D.plan, recorded: recorded || undefined });
    let total = 0;
    for (const stage of [...new Set(D.plan.map((p) => p.stage))]) {
      await sleep(T(700));
      if (stage === D.plan[D.plan.length - 1].stage) {
        e('agent.ask', { source: 'gist', ...D.ask, wait: qs.has('noask') ? 0 : D.ask.wait });
        const picked = await new Promise((r) => { waiters[runId + 'gist'] = r; setTimeout(() => r(null), qs.has('noask') ? 300 : 90000); });
        if (!picked) { e('agent.step', { source: 'gist', text: 'No answer, going with: ' + D.ask.options[0] }); await sleep(1700); }
        e('agent.answer', { source: 'gist', data: {} });
      }
      e('stage.started', { stage });
      const srcs = D.plan.filter((p) => p.stage === stage);
      await Promise.all(srcs.map(async (p, k) => {
        await sleep(T(250 * k));
        e('agent.started', { source: p.source, view_url: 'https://example.com/live/' + p.source, lens: p.lens, name: p.name,
          ...(p.indicative ? { indicative: true } : {}), ...(D.candOf[p.source] ? { candidate: D.candOf[p.source] } : {}) });
        const ss = D.steps[p.source];
        for (let j = 0; j < ss.length; j++) {
          await sleep(T(900 + Math.random() * 900));
          e('agent.step', { source: p.source, text: ss[j], shot: sh(p.source, j) }); total++;
        }
        if (p.source === D.failSource) { e('agent.error', { source: p.source, error: 'Site asked for a login; skipped' }); return; }
        const fshots = [sh(p.source, ss.length - 1)];
        e('agent.answer', { source: p.source, data: { findings: [{ shots: fshots }, { shots: fshots }, { shots: fshots }] } });
      }));
    }
    await sleep(T(900));
    e('synthesis', D.synth);
    if (D.recheck) { await sleep(T(1200)); e('synthesis', D.recheck(D.synth)); }
    await sleep(T(300));
    e('run.done', { stats: { agents: D.plan.length, sites: D.sites, steps: total, seconds: 412 } });
    await actScript(runId, e);
  }


  const playback = {
        headline: 'A safe, roomy automatic estate for two new babies, around £18k',
        summary: 'You want space and safety first, low running costs for the long drives to family, and no surprises from the seller.',
        focus: { label: 'Areas we’ll search first', items: ['Harrogate', 'Wakefield', 'Bradford'], why: 'Most automatic estates in budget within 40 minutes of Leeds.', line: '', field: 'focus' },
        priorities: ['Safety rating', 'Boot space', 'Running costs', 'Reliability', 'Low mileage'],
        deal_breakers: ['Manual gearbox', 'No service history'],
        trade_offs: ['A huge boot beats seven seats', 'Will go a little older for a lower mileage'],
        may_do_alone: ['Search listing sites and read reviews', 'Shortlist and compare', 'Draft test drive requests'],
        must_ask_first: ['Sending anything to a dealer', 'Going over £18k'],
      };
  let scoutDoneAt = 0;
  const scoutFacts = [
    { fact: 'Estates with a 600+ litre boot start around £12k used', source: 'AutoTrader', url: 'https://www.autotrader.co.uk/' },
    { fact: 'Five-star family estates from 2019 onwards: Octavia, Golf, Corolla', source: 'Euro NCAP', url: 'https://www.euroncap.com/' },
    { fact: 'Most automatic listings within 40 miles of Leeds sit between £14k and £22k', source: 'AutoTrader', url: 'https://www.autotrader.co.uk/' },
    { fact: 'Hybrid estates average 55+ mpg on motorway runs', source: 'gov.uk', url: 'https://www.gov.uk/' },
  ];
  const scoutFindings = {
    'scout-market': [{ subject: 'Automatic estates near Leeds', summary: '312 listings, most between £14k and £22k', url: 'https://www.autotrader.co.uk/' },
      { subject: 'Big-boot estates', summary: 'Octavia, Golf and Passat estates have 600+ litre boots', url: 'https://www.autotrader.co.uk/' }],
    'scout-ratings': [{ subject: 'Five-star family estates', summary: 'Octavia, Golf and Corolla all scored five stars from 2019', url: 'https://www.euroncap.com/' }],
  };
  async function scoutScript(runId, emit) {
    const e = (type, data) => emit({ t: Date.now() / 1000, run: runId, type, data });
    const st = { 'scout-market': ['Searching estates near Leeds', 'Reading the price spread', 'Counting automatics'], 'scout-ratings': ['Opening family car ratings', 'Filtering 2019 onwards', 'Noting five-star models'] };
    const sp = [
      { source: 'scout-market', lens: 'Market scan', name: 'AutoTrader', url: 'https://www.autotrader.co.uk/', stage: 'scout' },
      { source: 'scout-ratings', lens: 'Ratings scan', name: 'Euro NCAP', url: 'https://www.euroncap.com/', stage: 'scout' },
    ];
    if (D.scout) { sp.splice(0, sp.length, ...D.scout.plan); Object.assign(st, D.scout.steps); }
    e('run.started', { plan: sp });
    if (MEM) e('memory.recalled', { facts: memFacts });
    e('stage.started', { stage: 'scout' });
    await Promise.all(sp.map(async (p) => {
      e('agent.started', { source: p.source });
      for (const t of st[p.source]) { await sleep(T(800 + Math.random() * 700)); e('agent.step', { source: p.source, text: t }); }
      const fs = (D.scout && D.scout.findings && D.scout.findings[p.source]) || (scoutFindings[p.source] || []);
      e('agent.answer', { source: p.source, data: { findings: fs } });
    }));
    await sleep(T(400));
    if (!D.planning) { e('plan.ready', D.planReady); await sleep(T(400)); }
    e('scout.done', { facts: D.scout ? D.scout.facts : scoutFacts, candidates: D.scout ? D.scout.candidates : ['Harrogate', 'Wakefield', 'Bradford'], ranges: {} });
    if (D.planning) { await sleep(T(1500)); e('plan.ready', { ...D.planReady, goal: '', planned: true }); }
    scoutDoneAt = Date.now();
    e('run.done', { stats: {} });
  }
  return {
    async handle(method, path, body) {
      await sleep(fast ? 10 : 180);
      if (path === '/api/health') return { voice: qs.has('voice') ? 'on' : 'off' };
      if (path === '/api/packs') return packs;
      if (path === '/api/examples') return ['We need a bigger car before the twins arrive, and we have no idea where to start.', 'I need new running shoes for my first half marathon, I overpronate a bit and my budget is about £120.', 'A week away in August that is actually restful for two adults and two kids.'];
      if (path === '/api/session') { i = 0; scoutDoneAt = 0; D = /shoe|trainer|running|marathon/i.test(body.goal || '') ? datasets.shoe : datasets.car; const p = D === datasets.shoe ? { name: 'generated', title: D.planReady.title, goal: body.goal } : packs.find((x) => x.name === body.pack) || packs[0]; return { id: 'mock1', pack: p, scout_run: 'mockscout' + Date.now(), planning: !!D.planning, invitation: null }; }
      if (path.endsWith('/survey')) {
        if (!scoutDoneAt || Date.now() - scoutDoneAt < 800) return { status: 'pending' };
        return { status: 'ready', survey: { title: 'A few questions, grounded in what we found', intro: 'Answer what you can. Every question is here because of something we saw on the sites.', questions: memInvs(D.invs), grounded_in: D.scout ? D.scout.facts : scoutFacts } };
      }
      if (path.endsWith('/answers')) { window.__mockAnswers = body; return withMemory(D.playback || playback); }
      if (path.endsWith('/answer')) { i++; return { invitation: D.invs[i] || null, ready: i >= 4, progress: { asked: i, total: D.invs.length } }; }
      if (path.endsWith('/playback')) return withMemory(D.playback || playback);
      if (path.endsWith('/go')) { window.__mockGo = body; return { run: 'mockrun' + Date.now() }; }
      if (path === '/api/replay') return { run: 'mockreplay' + Date.now() };
      throw new Error('mock: unknown ' + path);
    },
    stream(runId, onEvent) {
      let live = true;
      if (runId.startsWith('mockscout')) { scoutScript(runId, (ev) => live && onEvent(ev)); return () => { live = false; }; }
      runScript(runId, (ev) => live && onEvent(ev), runId.startsWith('mockreplay'));
      return () => { live = false; };
    },
    async reply(runId, source, text) { const w = waiters[runId + source]; if (w) w(text || true); return { ok: true }; },
    // No network geocoding in mock mode: the default text maps to the invitation's own lat/lng.
    // ?mock=1&voice: the mic and speaker buttons, with a canned transcript and a short tone instead of the network.
    async transcribe(blob) { await sleep(fast ? 50 : 900); return 'We need a bigger car before the twins arrive, and we have no idea where to start.'; },
    async speak(text) {
      await sleep(fast ? 50 : 500);
      const rate = 8000, n = rate * 0.6, buf = new DataView(new ArrayBuffer(44 + n));
      const w = (o, str) => [...str].forEach((c, i) => buf.setUint8(o + i, c.charCodeAt(0)));
      w(0, 'RIFF'); buf.setUint32(4, 36 + n, true); w(8, 'WAVEfmt '); buf.setUint32(16, 16, true); buf.setUint16(20, 1, true);
      buf.setUint16(22, 1, true); buf.setUint32(24, rate, true); buf.setUint32(28, rate, true); buf.setUint16(32, 1, true);
      buf.setUint16(34, 8, true); w(36, 'data'); buf.setUint32(40, n, true);
      for (let i = 0; i < n; i++) buf.setUint8(44 + i, 128 + Math.round(40 * Math.sin(i / 6)) * (1 - i / n));
      return new Blob([buf], { type: 'audio/wav' });
    },
    async geocode(text, inv) { await sleep(fast ? 10 : 200); return inv && inv.lat != null ? { lat: inv.lat + (text === inv.default ? 0 : 0.01), lng: inv.lng } : { lat: 53.8, lng: -1.55 }; },
    async reverse(lat, lng) { await sleep(fast ? 10 : 200); return `Pinned spot near ${lat.toFixed(3)}, ${lng.toFixed(3)}`; },
    async approveAll(runId) { await sleep(fast ? 10 : 150); Object.keys(acts).filter((k) => k.startsWith(runId)).forEach((k) => { const w = acts[k]; delete acts[k]; w('approve'); }); return { status: 'approved' }; },
    async act(runId, id, verb) { await sleep(fast ? 10 : 150); const w = acts[runId + id]; delete acts[runId + id]; if (w) w(verb); return { status: verb }; },
  };
}
