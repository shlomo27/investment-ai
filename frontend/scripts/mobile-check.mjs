/**
 * Mobile layout check — renders the app at phone size and fails on anything
 * that spills outside the viewport.
 *
 * Written because the phone screenshot showed the desktop sidebar eating a
 * sixth of the width and the sort control pushed off the edge entirely. The
 * page-level `overflow-x: hidden` in index.css stops the whole layout being
 * draggable sideways, but it also HIDES elements that overflow — so measuring
 * document.scrollWidth proves nothing. This walks every element instead and
 * reports any whose box leaves the viewport: content the user can neither see
 * nor tap.
 *
 * Run it before taking App Store screenshots.
 *
 *   npm run build && npx vite preview --port 4173 &
 *   npm i --no-save playwright
 *   node scripts/mobile-check.mjs
 *
 * The API is stubbed, so no backend is needed.
 */
import { createRequire } from 'module';

// Through require: an import does not find a Playwright installed for the machine.
const { chromium, devices } = createRequire(import.meta.url)('playwright');

const BASE = 'http://127.0.0.1:4173';
const OUT = process.env.SHOTS || 'mobile-shots';

const user = {
  id: 1, email: 'demo@test.co', full_name: 'שלמה', phone: '+972500000000',
  risk_profile: 'PASSIVE', risk_score: 50, cash_balance: 0,
  max_single_asset_exposure: 0.03, investment_type: 'BOTH',
  allows_volatile: true, allows_leveraged: false, allows_short: true,
  is_active: true, is_onboarded: true, is_admin: true, preferred_language: 'he',
  notification_email: true, notification_sms: false, notification_push: true,
  alert_frequency: 'REALTIME', totp_enabled: false, telegram_linked: false,
  created_at: '2026-01-01T00:00:00Z',
  subscription_tier: 'FREE', is_pro: false,
  watchlist_limit: 2, recommendation_limit: 5,
};

const rec = (id, symbol, name, type, conf, price, target, stop) => ({
  id, symbol, recommendation_type: type, status: 'APPROVED',
  confidence_score: conf, target_price: target, stop_loss: stop,
  current_price_at_recommendation: price,
  fundamental_analysis: { thesis: 'תזה לדוגמה', direction_bias: 'LONG' },
  fundamental_notes: null, sentiment_data: null,
  senior_review_notes: 'ועדת ההשקעות מאשרת את הפוזיציה בהקצאה מופחתת של 1.5% בלבד בשל חסרי נתונים.',
  senior_notes: null,
  technical_analysis: { timing_signal: 'BUY_NOW', technical_score: 72, current_price: price },
  risk_factors: [], expected_return_pct: 12.4,
  trigger_type: null, trigger_details: null,
  asset_name: name, sector: 'Technology', risk_level: 'HIGH', beta: 1.36,
  reasoning_locked: false,
  created_at: '2026-09-14T09:00:00Z', approved_at: '2026-09-14T09:00:00Z',
  presented_at: null,
});

const recs = [
  rec(1, 'HOG', 'Harley-Davidson', 'SELL', 55, 27.59, 21.50, 32.50),
  rec(2, 'APP', 'AppLovin', 'BUY', 55, 320.56, 400.00, 275.00),
  rec(3, 'NVDA', 'NVIDIA Corporation', 'STRONG_BUY', 78, 184.20, 240.00, 160.00),
  rec(4, 'VRTX', 'Vertex Pharmaceuticals', 'BUY', 64, 412.10, 480.00, 372.00),
];

// The stocks of the month: off for the first round (what a customer has until
// the list is opened), on for the second.
let newLook = false;
// Someone who follows nothing yet is told what to do with the list.
let newcomer = false;
const situation = (symbol, event) => ({ as_of: '2026-12-28', price: 232.42, zone: event === 'enters_bear' ? 'bear' : 'bull', average: { price: 194.81, away_pct: -16.2 },
  support: { price: 184.44, away_pct: -20.6 }, resistance: event === 'breaks_resistance' ? null : { price: 282.5, away_pct: 20.3 },
  event, event_day: event ? '2026-12-22' : null, event_level: event ? 225 : null, past: { rose: event ? 66 : 56, any: 57, cases: 1218 } });
const EVENTS = { MRNA: 'back_above_support', SNDK: 'back_below_resistance', NVDA: 'breaks_resistance' };
const monthly = { open: false, preview: true, month: '2027-01', chosen_on: '2027-01-04', size: 20, of: 892, more: 15,
  left: ['LITE', 'DOCN', 'VICR', 'ILMN', 'HAE', 'DAR', 'ATI', 'MOG-A', 'ANF', 'EAT'].map((symbol) => ({ symbol, name: symbol })),
  stocks: [['MRNA', 'Moderna Inc.', 'Health Care', 574.3, ['burns_cash', 'loss', 'wild', 'dividend', 'pinned']], ['SNDK', 'Sandisk', 'Information Technology', 1135.5, ['fell', 'debt']],
    ['BTSG', 'BrightSpring Health Services Holdings', 'Communication Services', 70.2, []], ['HOG', 'Harley-Davidson', 'Consumer Discretionary', 63.6, null]]
    .map(([symbol, name, sector, rise, warnings], i) => ({ symbol, name, sector, place: i + 1, rise, price: 100, since: '2027-01', new: i > 0, grade: [99, 55, 12, null][i], warnings })) };
const explained = { status: 'ready', symbol: 'MRNA', name: 'Moderna Inc.', written_at: '2027-01-05T07:10:00Z', price: 234.82, business: 'החברה מפתחת תרופות וחיסונים.',
  summary: 'המניה עלתה מאוד בשנה האחרונה, אבל החברה עדיין מפסידה כסף ותלויה באישור של תרופות חדשות.', price_view: 'המחיר רחוק מעל הממוצע של 200 הימים האחרונים.',
  strengths: ['המכירות ברבעון האחרון גדלו לעומת השנה שעברה.'], risks: ['החברה מפסידה כסף כבר כמה רבעונים.'], watch: [{ text: 'הדוח הרבעוני הבא.', date: '2027-02-12' }],
  facts: { statements_to: '2026-09-30', trend: { year: 574, market_year: 18 }, warnings: [] } };
const results = { ours: -11.5, index: -3.8, won: 1, closed: 2, worst: { month: '2026-10', ours: -7.3, index: -2.3 }, warned: { n: 22, gap: -10.8 }, clear: { n: 18, gap: 0.3 },
  line: Array.from({ length: 60 }, (_, i) => ({ day: new Date(Date.UTC(2026, 9, 2) + i * 86400000 * 1.45).toISOString().slice(0, 10), ours: -i / 5, index: -i / 15 })),
  months: ['2026-10', '2026-11'].map((month, i) => ({ month, from: `${month}-02`, to: `${month}-28`, closed: i === 0, ours: -7.3 + i * 3, index: -2.3 + i, changes: i ? 5 : 20, unpriced: i,
    stocks: ['ATI', 'ROIV', 'GKOS', 'MRNA', 'TGT', 'WDC'].map((symbol, k) => ({ symbol, ours: 25.8 - k * 9, warnings: k % 2 ? ['wild'] : [] })) })) };

const json = (body) => ({ status: 200, contentType: 'application/json', body: JSON.stringify(body) });

const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_PATH || '/opt/pw-browsers/chromium' });
const ctx = await browser.newContext({ ...devices['iPhone 14 Pro Max'] });

await ctx.route('**/api/v1/**', async (route) => {
  const url = route.request().url();
  if (url.includes('/auth/me')) return route.fulfill(json(user));
  if (url.includes('/recommendations/hidden-count'))
    return route.fulfill(json({ hidden_total: 0, hidden_short: 0, hidden_volatile: 0, locked_by_tier: 23, tier: 'FREE', recommendation_limit: 5 }));
  if (url.includes('/recommendations/unread-count')) return route.fulfill(json({ count: 9 }));
  if (url.includes('/recommendations/inbox')) return route.fulfill(json([]));
  if (url.includes('/recommendations/scan-activity')) return route.fulfill(json({ items: [], totals: {} }));
  if (url.match(/\/recommendations\/?(\?|$)/)) return route.fulfill(json(recs));
  if (url.includes('/performance/signal-backtest')) return route.fulfill(json({ status: { state: 'done' }, result: {meta:{years:5,symbols:['NVDA','AMZN','BMRN','CB','GOOGL','MRVL'],skipped:[],from:'2021-12-20',to:'2026-11-14',finished_at:'2026-12-17',entry:'next',horizons:[5,20,60]},baseline:{n:7400,h20_avg:1.4,h20_up_pct:56.2,h20_vs_spy:0.3},buy:{all:{n:412,h20:{n:405,hit_pct:58.4,avg:2.1,median:1.6,avg_vs_spy:0.9,beat_spy_pct:53.1},drawdown20:{fell_5:41.2,fell_8:24.5,fell_10:16.8,fell_15:6.1},stopped_then_recovered:{stop_5:38.4,stop_8:27.0,stop_10:19.2,stop_15:9.5}},by_strength:{STRONG:{n:60,h20:{n:60,hit_pct:63.3,avg:3.2,median:3.2,avg_vs_spy:1.8,beat_spy_pct:57.0}},MODERATE:{n:345,h20:{n:345,hit_pct:57.5,avg:1.9,median:1.9,avg_vs_spy:0.7,beat_spy_pct:52.4}}},by_trend:{with_trend:{n:250,h20:{n:250,hit_pct:60.1,avg:2.5,median:2.5,avg_vs_spy:1.2,beat_spy_pct:55.0}},against_trend:{n:155,h20:{n:155,hit_pct:55.6,avg:1.4,median:1.4,avg_vs_spy:0.4,beat_spy_pct:50.1}}},by_market:{spy_above_200:{n:300,h20:{n:300,hit_pct:61.0,avg:2.6,median:2.6,avg_vs_spy:1.1,beat_spy_pct:54.2}},spy_below_200:{n:105,h20:{n:105,hit_pct:50.5,avg:0.6,median:0.6,avg_vs_spy:-0.3,beat_spy_pct:48.0}}},by_year:{'2022':{n:130,h20:{n:130,hit_pct:52.0,avg:-1.2,median:-1.2,avg_vs_spy:-0.8,beat_spy_pct:45.1}},'2023':{n:140,h20:{n:140,hit_pct:61.2,avg:3.4,median:3.4,avg_vs_spy:1.9,beat_spy_pct:58.3}},'2024':{n:142,h20:{n:142,hit_pct:59.0,avg:2.0,median:2.0,avg_vs_spy:1.0,beat_spy_pct:54.0}}}},sell:{all:{n:210,h20:{n:210,hit_pct:46.2,avg:0.4,median:0.4,avg_vs_spy:-0.6,beat_spy_pct:52.1}},by_strength:{STRONG:{n:40,h20:{n:40,hit_pct:51.0,avg:-0.8,median:-0.8,avg_vs_spy:-1.4,beat_spy_pct:55.0}},MODERATE:{n:170,h20:{n:170,hit_pct:45.1,avg:0.7,median:0.7,avg_vs_spy:-0.4,beat_spy_pct:51.3}}},by_trend:{with_trend:{n:120,h20:{n:120,hit_pct:49.0,avg:-0.2,median:-0.2,avg_vs_spy:-0.9,beat_spy_pct:54.0}},against_trend:{n:90,h20:{n:90,hit_pct:42.0,avg:1.2,median:1.2,avg_vs_spy:0.1,beat_spy_pct:49.0}}},by_market:{},by_year:{}},buy_by_symbol:{best:[],worst:[]}} }));
  if (url.includes('/auth/admin/user-stats')) return route.fulfill(json({
    total: 37, pro: 3, following: 21, telegram: 6, push: 18,
    signups: { today: 2, week: 11, month: 37 }, active: { today: 9, week: 19, month: 30 },
    providers: { apple: 19, email: 12, google: 6 }, languages: { he: 22, en: 13, de: 2 },
    signups_by_day: Array.from({ length: 30 }, (_, i) => [new Date(Date.UTC(2026, 10, 7) + i * 86400000).toISOString().slice(0, 10), [0,1,0,2,1,0,3,1,2,0][i % 10]]),
  }));
  if (url.includes('/monthly-list/situations')) return route.fulfill(json({ situations: Object.fromEntries(
    new URL(url).searchParams.get('symbols').split(',').map((x) => [x, situation(x, EVENTS[x] ?? null)])) }));
  if (url.includes('/monthly-list/admin')) return route.fulfill(json(newLook
    ? { month: '2027-01', chosen_on: '2027-01-04', open: false, of: 892, size: 20, explained: 17, warned: 9, choosing: false } : { month: null, choosing: false }));
  if (url.includes('/monthly-list/results')) return route.fulfill(json(results));
  if (url.includes('/monthly-list')) return route.fulfill(json(newLook ? monthly : { open: false, preview: false, month: null, stocks: [], left: [], more: 0 }));
  if (url.includes('/watchlist/explanations/')) return route.fulfill(json(explained));
  if (url.includes('/watchlist')) return route.fulfill(json(newcomer ? [] : [
    { id: 7, symbol: 'NVDA', asset_name: 'NVIDIA Corporation', current_price: 216.0, technical_signal: 'STRONG_BUY',
      last_technical_analysis: { timing_signal: 'STRONG_BUY', technical_score: 74 }, alert_on_technical_signal: true },
  ]));
  if (url.includes('/market/regime/detail')) {
    const days = Array.from({ length: 252 }, (_, i) => new Date(Date.UTC(2025, 10, 10) + i * 86400000 * 1.45).toISOString().slice(0, 10));
    return route.fulfill(json({
      current: { regime: 'CORRECTION', score: 5, as_of: '2026-11-06T22:00:00Z', since: '2026-11-03T22:00:00Z', reasons: [
        { layer: 'trend', points: 1, en: '', he: '', code: 'spy_below_50', vars: {} },
        { layer: 'stress', points: 1, en: '', he: '', code: 'vix_elevated', vars: { v: 27 } },
        { layer: 'stress', points: 1, en: '', he: '', code: 'hy_widening', vars: { v: 1.2 } } ] },
      latest: null, pending: { regime: 'STRESS', count: 1 },
      indicators: [
        { key: 'spy_vs_200', layer: 'trend', value: 1.8, status: 'ok' },
        { key: 'spy_vs_50', layer: 'trend', value: -2.6, status: 'warn' },
        { key: 'drawdown', layer: 'trend', value: 6.7, status: 'ok' },
        { key: 'vix', layer: 'stress', value: 27, status: 'warn' },
        { key: 'hy_spread', layer: 'stress', value: 4.8, status: 'ok' },
        { key: 'hy_widening_1m', layer: 'stress', value: 1.2, status: 'warn' },
        { key: 'stlfsi', layer: 'stress', value: 0.3, status: 'warn' },
        { key: 'nfci', layer: 'stress', value: -0.2, status: 'ok' },
        { key: 'yield_curve', layer: 'stress', value: 0.2, status: 'warn', note: 'uninverted' },
        { key: 'breadth', layer: 'breadth', value: 38, status: 'warn' },
        { key: 'region_europe', layer: 'global', value: -3.1, drawdown: 9.5, status: 'warn' },
        { key: 'region_japan', layer: 'global', value: 2.4, drawdown: 4.0, status: 'ok' },
        { key: 'region_china', layer: 'global', value: 5.2, drawdown: 7.1, status: 'ok' },
        { key: 'region_emerging', layer: 'global', value: 1.1, drawdown: 6.0, status: 'ok' },
        { key: 'region_smallcaps', layer: 'global', value: -1.4, drawdown: 8.2, status: 'warn' },
        { key: 'eu_hy_spread', layer: 'global', value: 3.6, status: 'ok' },
        { key: 'dollar_1m', layer: 'global', value: 1.2, status: 'ok' },
        { key: 'yen_1m', layer: 'global', value: -0.8, status: 'ok' } ],
      series: {
        spy: days.map((d, i) => [d, 520 + i * 0.25 + 8 * Math.sin(i / 9), i > 49 ? 520 + i * 0.25 - 6 : null, i > 199 ? 520 + i * 0.25 - 20 : null]),
        vix: days.map((d, i) => [d, 16 + 6 * Math.abs(Math.sin(i / 20))]),
        hy_spread: days.map((d, i) => [d, 3.4 + 0.8 * Math.abs(Math.sin(i / 30))]) },
      history: [{ at: '2026-11-03T22:00:00Z', from: 'HEALTHY', to: 'CORRECTION', score: 4, spy_1w_pct: -1.2, spy_1m_pct: null }],
      exposure: { followed: 2, near_stop: [{ symbol: 'KKR', price: 95.66, stop: 94, gap_pct: 1.7 }], volatile: [{ symbol: 'NVDA', beta: 1.8 }] },
    }));
  }
  // A market under stress, so the gauge renders with reasons.
  if (url.includes('/market/regime')) return route.fulfill(json({ current: {
    regime: 'STRESS', score: 9, as_of: '2026-11-06T22:00:00Z', reasons: [
      { layer: 'trend', points: 2, en: '', he: '', code: 'spy_below_200', vars: {} },
      { layer: 'stress', points: 2, en: '', he: '', code: 'hy_stress', vars: { v: 7.2 } },
      { layer: 'stress', points: 1, en: '', he: '', code: 'vix_elevated', vars: { v: 29 } },
    ] } }));
  if (url.includes('/portfolio')) return route.fulfill(json([]));
  if (url.includes('/billing/status'))
    return route.fulfill(json({ tier: 'FREE', is_pro: false, expires_at: null, source: null, watchlist_limit: 2, recommendation_limit: 5, full_research: false }));
  return route.fulfill(json([]));
});

const page = await ctx.newPage();
await page.addInitScript(() => {
  localStorage.setItem('access_token', 'stub');
  localStorage.setItem('refresh_token', 'stub');
});

await page.goto(`${BASE}/recommendations`, { waitUntil: 'networkidle' });
await page.waitForTimeout(1500);

// Anything in the header overlapping or clipped?
const header = await page.evaluate(() => {
  const h = document.querySelector('header');
  if (!h) return null;
  const hr = h.getBoundingClientRect();
  return {
    headerBox: [Math.round(hr.left), Math.round(hr.top), Math.round(hr.width), Math.round(hr.height)],
    children: [...h.querySelectorAll('*')].filter(e => {
      const r = e.getBoundingClientRect(); return r.width && r.height;
    }).map(e => {
      const r = e.getBoundingClientRect();
      return { tag: e.tagName.toLowerCase(), text: (e.textContent||'').trim().slice(0,18),
               box: [Math.round(r.left), Math.round(r.top), Math.round(r.width), Math.round(r.height)],
               clipped: r.bottom > hr.bottom + 1 || r.top < hr.top - 1 };
    }),
  };
});
console.log('HEADER:', JSON.stringify(header, null, 1));

// overflow-x:hidden on <body> stops the PAGE dragging sideways, but it also
// hides elements that spill — so measuring the document proves nothing. Walk
// every element and report anything whose box leaves the viewport: that is
// content the user can neither see nor tap.
const metrics = await page.evaluate(() => {
  const vw = document.documentElement.clientWidth;
  const bad = [];
  for (const el of document.querySelectorAll('body *')) {
    const r = el.getBoundingClientRect();
    if (r.width === 0 || r.height === 0) continue;
    if (getComputedStyle(el).position === 'fixed') continue;
    if (r.right > vw + 1 || r.left < -1) {
      bad.push({
        tag: el.tagName.toLowerCase(),
        text: (el.textContent || '').trim().slice(0, 32),
        left: Math.round(r.left), right: Math.round(r.right),
      });
    }
  }
  return {
    viewport: vw,
    sidebarVisible: !!document.querySelector('aside') &&
      getComputedStyle(document.querySelector('aside')).display !== 'none',
    bottomNav: !!document.querySelector('nav[class*="fixed"]'),
    offscreen: bad.slice(0, 8),
    offscreenCount: bad.length,
  };
});
console.log(JSON.stringify(metrics, null, 2));
console.log(metrics.offscreenCount === 0
  ? 'PASS: nothing spills outside the viewport'
  : `FAIL: ${metrics.offscreenCount} element(s) off-screen`);

await page.screenshot({ path: `${OUT}/m-signals.png` });

// The More sheet — the only route to Portfolio/Orders/Settings on a phone.
await page.click('nav button:has-text("עוד")');
await page.waitForTimeout(400);
await page.screenshot({ path: `${OUT}/m-more.png` });
await page.keyboard.press('Escape');

// Every authenticated route, not a sample. /fund was skipped the first time
// and was exactly where the next cut-off row turned up.
const ROUTES = [
  ['/fund', 'm-fund'],
  ['/watchlist', 'm-watchlist'],
  ['/portfolio', 'm-portfolio'],
  ['/orders', 'm-orders'],
  ['/performance', 'm-performance'],
  ['/dashboard', 'm-dashboard'],
  ['/market', 'm-market'],
  ['/settings', 'm-settings'],
];
/** Opens everything on a screen that folds, so that it is measured too. */
const unfold = {
  '/recommendations': async () => {
    await page.click('text=איך הן נבחרות?');
    for (const [i, label] of [[0, 'הסבר'], [1, 'על הגרף'], [2, 'על הגרף']]) await page.locator(`button:has-text("${label}")`).nth(i).click();
  },
  '/watchlist': async () => { await page.locator('button:has-text("הסבר")').first().click(); await page.locator('button:has-text("▼")').first().click(); },
  '/fund': async () => { await page.locator('table button[aria-expanded]').first().click(); await page.click('text=פתח ללקוחות'); },
};
const rounds = [...ROUTES.map((r) => [...r, false]), ['/recommendations', 'm-newcomer', true, true], ['/watchlist', 'm-newcomer-watchlist', true, true], ['/recommendations', 'm-monthly', true], ...ROUTES.map(([r, n]) => [r, `${n}-new`, true])];
let failures = metrics.offscreenCount ? 1 : 0;
for (const [route, name, look, fresh] of rounds) {
  newLook = look;
  newcomer = !!fresh;
  await page.goto(`${BASE}${route}`, { waitUntil: 'networkidle' });
  await page.waitForTimeout(900);
  if (look && !fresh && unfold[route]) { await unfold[route](); await page.waitForTimeout(600); }
  const off = await page.evaluate(() => {
    const vw = document.documentElement.clientWidth;
    const bad = [];
    // An element inside a horizontally scrollable ancestor is reachable by
    // swiping, so it is not a defect — only content with no way to scroll to
    // it counts.
    const scrollable = (el) => {
      for (let p = el.parentElement; p; p = p.parentElement) {
        const ov = getComputedStyle(p).overflowX;
        if ((ov === 'auto' || ov === 'scroll') && p.scrollWidth > p.clientWidth + 1) return true;
      }
      return false;
    };
    for (const el of document.querySelectorAll('body *')) {
      const r = el.getBoundingClientRect();
      if (!r.width || !r.height) continue;
      if (getComputedStyle(el).position === 'fixed') continue;
      if (r.right > vw + 1 || r.left < -1) {
        if (!scrollable(el)) bad.push((el.textContent || '').trim().slice(0, 28));
      }
    }
    return bad;
  });
  if (off.length) failures++;
  console.log(`${route}${fresh ? ' (newcomer)' : look ? ' (new)' : ''}: ${off.length === 0 ? 'PASS' : `FAIL — unreachable: ${JSON.stringify(off.slice(0,4))}`}`);
  await page.screenshot({ path: `${OUT}/${name}.png`, fullPage: route === '/market' || look });
}

await browser.close();
process.exit(failures ? 1 : 0);
