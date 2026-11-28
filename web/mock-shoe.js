// Offline UI fixture for ?mock=1 when the goal is about running shoes (dev only).
// A generated plan with different stages, no areas, no calendar step and no photos,
// so the screens are checked against a journey that is not the house one.
const plan = [
  { source: 'reviews', lens: 'Reviews', name: 'RunRepeat lab tests', url: 'https://runrepeat.com/', stage: 'research' },
  { source: 'gait', lens: 'Gait advice', name: 'Runner’s World', url: 'https://www.runnersworld.com/uk/', stage: 'research' },
  { source: 'prices', lens: 'Prices', name: 'SportsShoes', url: 'https://www.sportsshoes.com/', stage: 'shops' },
  { source: 'stock', lens: 'In stock near you', name: 'Runners Need', url: 'https://www.runnersneed.com/', stage: 'shops' },
  { source: 'sizes', lens: 'Size check', name: 'The product page', url: null, stage: 'check' },
];
const steps = {
  reviews: ['Searched stability trainers for half marathons', 'Reading the cushioning scores', 'Comparing heel drop and weight'],
  gait: ['Opened the overpronation guide', 'Noting which shoes add support'],
  prices: ['Searching size 9 under £120', 'Sorting by price', 'Saving 5 matches'],
  stock: ['Checking shops within 5 miles', 'Reading click-and-collect times'],
  sizes: ['Opened the product page', 'Checked the size 9 stock', 'Read the returns policy'],
};
const g = (key, label, value, kind, source, icon) => ({ key, label, value, kind, source, url: '', ...(icon ? { icon } : {}) });

export const shoeData = {
  plan, steps,
  hues: { reviews: 260, gait: 150, prices: 20, stock: 190, sizes: 50 },
  candOf: {}, failSource: '', sites: 5,
  invs: [
    { id: 's1', widget: 'slider', dimension: 'budget', prompt: 'What’s the most you’d spend?', why: 'Most stability shoes sit between £90 and £150.', min: 60, max: 200, step: 5, unit: '£', default: 120 },
    { id: 's2', widget: 'this_or_that', dimension: 'feel', prompt: 'Which matters more on long runs?', why: 'Cushioned shoes are heavier; light ones feel faster but give less support.', options: ['Soft and cushioned', 'Light and quick'] },
    { id: 's3', widget: 'choice', dimension: 'surface', prompt: 'Where will you mostly run?', why: 'Road and trail shoes have different grip and protection.', options: ['Road', 'Trail', 'A mix'] },
    { id: 's4', widget: 'toggle_set', dimension: 'deal_breakers', prompt: 'Any of these you’d love, or rule out?', why: 'We filter these out before you see anything.', options: ['Heel drop over 10 mm', 'No returns after running', 'Over 300 g'] },
    { id: 's5', widget: 'rank', dimension: 'priorities', prompt: 'Put these in your order.', why: 'When shoes tie, this breaks it.', options: ['Support', 'Cushioning', 'Weight', 'Price'] },
  ],
  playback: {
    headline: 'A supportive road shoe for your first half marathon, under £120',
    summary: 'Support first for your overpronation, then cushioning for the long runs, and a shop that takes them back if they rub.',
    focus: { label: 'Shops we’ll check first', items: ['SportsShoes', 'Runners Need', 'Sweatshop'], why: 'They stock the most stability shoes in size 9 under £120.', line: '', field: 'focus' },
    priorities: ['Support', 'Cushioning', 'Weight', 'Price'],
    deal_breakers: ['Heel drop over 10 mm', 'No returns after running'],
    trade_offs: ['Soft and cushioned beats light and quick'],
    may_do_alone: ['Read reviews and compare prices', 'Check stock near you'],
    must_ask_first: ['Reserving or paying for anything'],
  },
  synth: {
    headline: 'Three stability road shoes under £120, all in stock in size 9 this week.',
    top: [
      { title: 'Brooks Adrenaline GTS 23', price: 110, area: 'Runners Need, Leeds', url: 'https://example.com/shoe-1',
        glance: [g('price', 'Price', '£110', 'money', 'Runners Need'), g('support', 'Support', 'Stability', 'text', 'RunRepeat'),
          g('drop', 'Heel drop', '12 mm', 'text', 'RunRepeat'), g('rating', 'Lab rating', '4.6 / 5', 'rating', 'RunRepeat'), g('returns', 'Run-test returns', 'Yes', 'yesno', 'Runners Need')],
        reasons: [{ text: 'The most support of the three, built for overpronation', brief_line: 'Support', evidence: [{ lens: 'Reviews', fact: 'Guide rails rated 5/5 for stability', source: 'RunRepeat', url: 'https://runrepeat.com/' }] },
          { text: '30-day run-test returns at the Leeds shop', brief_line: 'No: No returns after running', evidence: [{ lens: 'In stock near you', fact: 'Returns within 30 days, even if worn', source: 'Runners Need', url: 'https://www.runnersneed.com/' }] }] },
      { title: 'ASICS GT-2000 12', price: 105, area: 'SportsShoes, online', url: 'https://example.com/shoe-2',
        glance: [g('price', 'Price', '£105', 'money', 'SportsShoes'), g('support', 'Support', 'Stability', 'text', 'RunRepeat'),
          g('drop', 'Heel drop', '8 mm', 'text', 'RunRepeat'), g('rating', 'Lab rating', '4.4 / 5', 'rating', 'RunRepeat'), g('returns', 'Run-test returns', null, 'yesno', 'SportsShoes')],
        reasons: [{ text: 'Softest landing of the three for long runs', brief_line: 'Cushioning', evidence: [{ lens: 'Reviews', fact: 'Highest cushioning score in the test', source: 'RunRepeat', url: 'https://runrepeat.com/' }] }] },
      { title: 'Saucony Guide 17', price: 95, area: 'Sweatshop, Leeds', url: 'https://example.com/shoe-3',
        glance: [g('price', 'Price', '£95', 'money', 'Sweatshop'), g('support', 'Support', 'Mild stability', 'text', 'Runner’s World'),
          g('drop', 'Heel drop', '6 mm', 'text', 'RunRepeat'), g('rating', 'Lab rating', '4.3 / 5', 'rating', 'RunRepeat'), g('returns', 'Run-test returns', 'Yes', 'yesno', 'Sweatshop')],
        reasons: [{ text: '£25 under budget and the lightest supportive option', brief_line: 'Price', evidence: [{ lens: 'Prices', fact: '£95 in size 9', source: 'SportsShoes', url: 'https://www.sportsshoes.com/' }] }] },
    ],
    areas: [],
    ruled_out: [{ title: 'Hoka Arahi 7', why: '£135 is over your limit of £120', brief_line: 'Budget: no more than £120' }],
    note: 'Ranked against your brief.',
    caveats: ['Try them on later in the day, when your feet are biggest', 'Bring the socks you race in'],
  },
  actions: [
    { id: 'buy-1', kind: 'checkout', title: 'Buy: Brooks Adrenaline GTS 23', detail: '£110 · Runners Need' },
    { id: 'buy-2', kind: 'checkout', title: 'Buy: ASICS GT-2000 12', detail: '£105 · SportsShoes' },
    { id: 'buy-3', kind: 'checkout', title: 'Buy: Saucony Guide 17', detail: '£95 · Sweatshop' },
  ],
  checkout: {
    'buy-1': { item: 'Brooks Adrenaline GTS 23', variant: 'UK 9 · Black/White', total: '£110.00', delivery_date: 'Tue 1 Dec', returns: 'Free returns within 30 days', shop: 'Runners Need', button: 'Pay now', pay: true, max_spend: '£120' },
    'buy-2': { item: 'ASICS GT-2000 12', variant: 'UK 9 · Blue', total: '£109.99', delivery_date: 'Wed 2 Dec', returns: '60-day returns', shop: 'SportsShoes', button: 'Place order', pay: false, handoff_url: 'https://www.sportsshoes.com/checkout', max_spend: '£120' },
    'buy-3': { error: 'stopped before paying: the total £128.50 is over your £120 limit' },
  },
  order: { order: 'Order RN-48213', confirmation: 'Arriving Tue 1 Dec. A receipt is on its way to your email.' },
  ask: { question: 'The Brooks only has size 9.5 left in Leeds. Reserve half a size up, or look further away?', options: ['Half a size up is fine', 'Look further away'] },
  to: (id) => (id === 'book-1' ? 'Runners Need Leeds' : 'SportsShoes'),
  message: 'Hello, could you hold a pair in size 9 for me to try on this Saturday? I won’t pay until I’ve tried them. Thanks.',
  confirmation: 'Reserved until Saturday 6pm. Nothing has been paid.',
  planReady: {
    title: 'Running shoes for your first half marathon',
    lenses: plan.filter((p) => p.url).map(({ lens, name, url }) => ({ lens, name, url })),
    questions: 5,
    built_on: ['Trail shoes for a first ultra'],
    actions: ['Buy your favourite pair, stopping at the payment page for your OK'],
  },
  planning: true,
  // the second synthesis, after a check agent opened pick 1: a photo and the checked mark
  recheck: (synth) => ({ ...synth, checked: ['https://example.com/shoe-1'],
    top: synth.top.map((t, i) => (i === 0 ? { ...t, photo: '/web/mock-assets/shoe-1.svg' } : t)) }),
  scout: {
    plan: [
      { source: 'scout-reviews', lens: 'Review scan', name: 'RunRepeat', url: 'https://runrepeat.com/', stage: 'scout' },
      { source: 'scout-prices', lens: 'Price scan', name: 'SportsShoes', url: 'https://www.sportsshoes.com/', stage: 'scout' },
    ],
    steps: { 'scout-reviews': ['Listing stability shoes', 'Reading the lab scores'], 'scout-prices': ['Searching size 9', 'Reading the price spread'] },
    facts: [
      { fact: 'Stability road shoes in size 9 run from £85 to £160', source: 'SportsShoes', url: 'https://www.sportsshoes.com/' },
      { fact: 'Lab tests rate Brooks, ASICS and Saucony highest for overpronation', source: 'RunRepeat', url: 'https://runrepeat.com/' },
    ],
    candidates: [],
  },
};
