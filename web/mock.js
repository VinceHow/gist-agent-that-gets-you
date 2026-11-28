// Offline UI fixture for ?mock=1 (dev only). Carries sample pack data on purpose;
// the client itself stays domain-free.
export function createMock(qs) {
  const packs = [
    { name: 'car', title: 'Find a car', goal: 'Buy a reliable family car that fits how you actually drive.',
      persona: { name: 'Sam and Priya', situation: 'Twins due in spring, long motorway trips to see family, around £18k.', opening: 'We need a bigger car before the twins arrive, and we have no idea where to start.' } },
    { name: 'trip', title: 'Plan a trip', goal: 'A week away that suits everyone.', persona: { name: 'Alex', situation: 'Two kids, one week in August.', opening: 'We want a holiday that is actually restful.' } },
  ];
  const invs = [
    { id: 'q1', widget: 'map_pin', dimension: 'base', prompt: 'Where do you usually set off from?', why: 'Distances to dealers are measured from here.', default: 'Leeds city centre' },
    { id: 'q2', widget: 'slider', dimension: 'budget', prompt: 'Where does the budget really top out?', why: 'We search a little under it and flag anything worth the stretch.', min: 8000, max: 35000, step: 500, unit: '£', default: 18000 },
    { id: 'q3', widget: 'this_or_that', dimension: 'body', prompt: 'If you can only have one, which wins?', why: 'This decides which listings we keep when the budget gets tight.', options: ['A huge boot', 'Seven seats'] },
    { id: 'q4', widget: 'slider', dimension: 'drive', prompt: 'How long is the longest regular drive?', why: 'Comfort and economy matter more on long runs.', min: 10, max: 240, step: 10, unit: 'min', default: 90 },
    { id: 'q5', widget: 'rank', dimension: 'priorities', prompt: 'Drag these into your order.', why: 'When options conflict, this is how we break the tie.', options: ['Safety rating', 'Running costs', 'Boot space', 'Reliability', 'Low mileage'] },
    { id: 'q6', widget: 'toggle_set', dimension: 'deal_breakers', prompt: 'Any of these a hard no?', why: 'Hard nos are filtered out before you ever see a listing.', options: ['Manual gearbox', 'Over 80k miles', 'Diesel', 'Private seller', 'No service history'] },
    { id: 'q7', widget: 'choice', dimension: 'age', prompt: 'How new does it need to be?', why: 'Age trades off against price and warranty.', options: ['Under 3 years', 'Under 6 years', "Doesn't matter"] },
    { id: 'q8', widget: 'text', dimension: 'other', prompt: 'Anything else we should know?', why: 'The small things often decide it.' },
  ];
  let i = 0;
  const waiters = {};
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const fast = qs.has('fast');
  const T = (ms) => (fast ? ms / 20 : ms);

  const plan = [
    { source: 'safety', lens: 'Safety', name: 'Euro NCAP ratings', url: 'https://www.euroncap.com/', stage: 'research' },
    { source: 'costs', lens: 'Running costs', name: 'Fuel economy and tax bands (gov.uk)', url: 'https://www.gov.uk/', stage: 'research' },
    { source: 'reliability', lens: 'Reliability', name: 'Owner reliability surveys', url: 'https://www.whatcar.com/', stage: 'research' },
    { source: 'reviews', lens: 'Reviews', name: 'Independent road tests', url: 'https://www.autoexpress.co.uk/', stage: 'research' },
    { source: 'listings', lens: 'Cars for sale', name: 'AutoTrader', url: 'https://www.autotrader.co.uk/', stage: 'listing' },
    { source: 'dealers', lens: 'Dealers', name: 'Dealer reviews', url: 'https://www.google.com/maps', stage: 'listing' },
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

  async function runScript(runId, emit, recorded) {
    const t = () => Date.now() / 1000;
    const e = (type, data) => emit({ t: t(), run: runId, type, data });
    e('run.started', { plan, recorded: recorded || undefined });
    let total = 0;
    for (const stage of ['research', 'listing', 'check']) {
      await sleep(T(700));
      if (stage === 'check') {
        e('agent.ask', { source: 'gist', question: 'The only seven-seater in budget has 92k miles. Stretch the mileage or the budget?', options: ['Stretch the mileage', 'Stretch the budget to £20k', 'Drop seven seats'] });
        await new Promise((r) => { waiters[runId + 'gist'] = r; setTimeout(r, qs.has('noask') ? 300 : 90000); });
        e('agent.answer', { source: 'gist', data: {} });
      }
      e('stage.started', { stage });
      const srcs = plan.filter((p) => p.stage === stage);
      await Promise.all(srcs.map(async (p, k) => {
        await sleep(T(250 * k));
        e('agent.started', { source: p.source, view_url: 'https://example.com/live/' + p.source });
        const ss = steps[p.source];
        for (let j = 0; j < ss.length; j++) {
          await sleep(T(900 + Math.random() * 900));
          e('agent.step', { source: p.source, text: ss[j] }); total++;
        }
        if (p.source === 'reliability') { e('agent.error', { source: p.source, error: 'Site asked for a login; skipped' }); return; }
        e('agent.answer', { source: p.source, data: { findings: [{}, {}, {}] } });
      }));
    }
    await sleep(T(900));
    e('synthesis', {
      top: [
        { title: '2021 Skoda Octavia Estate SE L', price: 17495, area: 'Harrogate', url: 'https://example.com/1', facts: { mileage: '31,200', gearbox: 'Automatic', boot_litres: 640, owners: 1 },
          reasons: ['Biggest boot in budget, room for two prams', 'Five-star safety, top of your list', 'Dealer 25 min from Leeds with strong reviews'],
          evidence: [{ lens: 'Safety', fact: 'Five stars, 92% adult occupant', source: 'Euro NCAP', url: 'https://www.euroncap.com/' }, { lens: 'Reviews', fact: '640 litre boot', source: 'Auto Express', url: 'https://www.autoexpress.co.uk/' }, { lens: 'Dealers', fact: '4.8 stars from 210 reviews', source: 'Google Maps', url: 'https://www.google.com/maps' }], },
        { title: '2020 Toyota Corolla Touring Sports Hybrid', price: 16950, area: 'Wakefield', url: 'https://example.com/2', facts: { mileage: '42,800', gearbox: 'Automatic', mpg: 58 },
          reasons: ['Lowest running costs on long trips', 'Most reliable model we found', 'Under budget by £1,050'],
          evidence: [{ lens: 'Running costs', fact: '58 mpg, £180 a year tax', source: 'gov.uk', url: 'https://www.gov.uk/' }, { lens: 'Reviews', fact: 'Top of owner satisfaction', source: 'What Car?', url: 'https://www.whatcar.com/' }] },
        { title: '2019 Volkswagen Golf Estate Life', price: 15800, area: 'Bradford', url: 'https://example.com/3', facts: { mileage: '55,100', gearbox: 'Automatic', owners: 2 },
          reasons: ['Full service history, as you asked', 'Quiet on the motorway per two reviews'],
          evidence: [{ lens: 'Cars for sale', fact: 'Full dealer history listed', source: 'AutoTrader', url: 'https://www.autotrader.co.uk/' }, { lens: 'Reviews', fact: 'Quiet cabin at 70 mph', source: 'Auto Express', url: 'https://www.autoexpress.co.uk/' }, { lens: 'Safety', fact: 'Five stars (2019)', source: 'Euro NCAP', url: 'https://www.euroncap.com/' }] },
      ],
      areas: [
        { name: 'Harrogate', summary: 'Two strong dealers, fewest listings', score: 8.4 },
        { name: 'Wakefield', summary: 'Most choice, mixed dealer reviews', score: 7.6 },
        { name: 'Bradford', summary: 'Cheapest, longer to reach', score: 6.9 },
      ],
      note: 'Three test drive requests are drafted and waiting for you. Nothing has been sent.',
    });
    await sleep(T(300));
    e('run.done', { stats: { agents: plan.length, sites: 9, steps: total, seconds: 412 } });
  }


  const playback = {
        headline: 'A safe, roomy automatic estate for two new babies, around £18k',
        summary: 'You want space and safety first, low running costs for the long drives to family, and no surprises from the seller.',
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
  async function scoutScript(runId, emit) {
    const e = (type, data) => emit({ t: Date.now() / 1000, run: runId, type, data });
    const sp = [
      { source: 'scout-market', lens: 'Market scan', name: 'AutoTrader', url: 'https://www.autotrader.co.uk/', stage: 'scout' },
      { source: 'scout-ratings', lens: 'Ratings scan', name: 'Euro NCAP', url: 'https://www.euroncap.com/', stage: 'scout' },
    ];
    e('run.started', { plan: sp });
    e('stage.started', { stage: 'scout' });
    const st = { 'scout-market': ['Searching estates near Leeds', 'Reading the price spread', 'Counting automatics'], 'scout-ratings': ['Opening family car ratings', 'Filtering 2019 onwards', 'Noting five-star models'] };
    await Promise.all(sp.map(async (p) => {
      e('agent.started', { source: p.source });
      for (const t of st[p.source]) { await sleep(T(800 + Math.random() * 700)); e('agent.step', { source: p.source, text: t }); }
      e('agent.answer', { source: p.source, data: {} });
    }));
    await sleep(T(400));
    e('scout.done', { facts: scoutFacts, candidates: ['Harrogate', 'Wakefield', 'Bradford'], ranges: {} });
    scoutDoneAt = Date.now();
    e('run.done', { stats: {} });
  }
  return {
    async handle(method, path, body) {
      await sleep(fast ? 10 : 180);
      if (path === '/api/packs') return packs;
      if (path === '/api/session') { i = 0; scoutDoneAt = 0; const p = packs.find((x) => x.name === body.pack) || packs[0]; return { id: 'mock1', pack: p, scout_run: 'mockscout' + Date.now() }; }
      if (path.endsWith('/survey')) {
        if (!scoutDoneAt || Date.now() - scoutDoneAt < 800) return { status: 'pending' };
        return { status: 'ready', survey: { title: 'A few questions, grounded in what we found', intro: 'Answer what you can. Every question is here because of something we saw on the sites.', questions: invs, grounded_in: scoutFacts } };
      }
      if (path.endsWith('/answers')) return playback;
      if (path.endsWith('/answer')) { i++; return { invitation: invs[i] || null, ready: i >= 4, progress: { asked: i, total: invs.length } }; }
      if (path.endsWith('/playback')) return playback;
      if (path.endsWith('/go')) return { run: 'mockrun' + Date.now() };
      if (path === '/api/replay') return { run: 'mockreplay' + Date.now() };
      throw new Error('mock: unknown ' + path);
    },
    stream(runId, onEvent) {
      let live = true;
      if (runId.startsWith('mockscout')) { scoutScript(runId, (ev) => live && onEvent(ev)); return () => { live = false; }; }
      runScript(runId, (ev) => live && onEvent(ev), runId.startsWith('mockreplay'));
      return () => { live = false; };
    },
    async reply(runId, source) { const w = waiters[runId + source]; if (w) w(); return { ok: true }; },
  };
}
