const assert=require('node:assert/strict');
const labels=require('../web/price-labels.js');
const money=n=>'₹'+n.toLocaleString('en-IN',{minimumFractionDigits:2,maximumFractionDigits:2});
// Fixtures follow the shapes of /api/market/quotes and the chart payload. The prices are synthetic.
const quote={price:1367.0,status:'cache_hit',source_at_utc:'2026-11-17T00:00:00+00:00',feed_health:{status:'current_session_bar'}};
const chart={symbol:'RELIANCE.NS',close:1367.2,interval:'15m',source_time:'2026-11-17T09:15:00.000Z'};  // 14:45 IST

const both=labels.describe({quote,chart,money});
assert.ok(both.headline.startsWith('Headline price: latest daily bar close ₹1,367.00'),'headline names its basis');
assert.ok(both.headline.includes('daily bar dated 17 Nov 2026'),'headline names the bar it comes from');
assert.ok(both.headline.includes('still forming during the session'),'a current-session daily bar is called forming');
assert.ok(both.headline.includes('provider research data, not an exchange tick'));
assert.ok(both.chart.startsWith('Chart: last 15-minute bar close ₹1,367.20'),'chart line names the timeframe and is a bar close');
assert.ok(both.chart.includes('bar starting 17 Nov 2026, 14:45 IST')&&both.chart.endsWith('close unverified'));
assert.ok(both.comparison.includes('₹0.20')&&both.comparison.includes('+0.015%')&&both.comparison.includes('above the headline price'));
assert.ok(both.comparison.includes('different bars'),'the reason for a difference is stated');
assert.equal(both.differs,true);

// Below, equal and daily-timeframe cases.
assert.ok(labels.describe({quote,chart:{...chart,close:1366.5},money}).comparison.includes('below the headline price'));
assert.ok(labels.describe({quote,chart:{...chart,close:1366.5},money}).comparison.includes('−0.037%'));
const same=labels.describe({quote,chart:{...chart,close:1367.0},money});
assert.equal(same.comparison,'The last chart bar close matches the headline price.');assert.equal(same.differs,false);
const daily=labels.describe({quote,chart:{...chart,interval:'1d',close:1367.0},money});
assert.equal(daily.comparison,'The chart and the headline show the same daily bar.');
assert.ok(daily.chart.startsWith('Chart: last daily bar close'));
assert.ok(daily.chart.includes('bar dated 17 Nov 2026')&&!daily.chart.includes('05:30'),'a daily bar is named by date, not by a midnight clock time');
assert.ok(labels.describe({quote,chart:{...chart,interval:'1wk'},money}).chart.includes('bar dated'));

// Floating-point noise below the shown precision is a tie, not a difference (seen live on NIFTY 50: "0.00 pts (+0.000%) above").
const noise=labels.describe({quote:{...quote,price:25387.4},chart:{...chart,close:25387.4+1e-9*4},money});
assert.equal(noise.comparison,'The last chart bar close matches the headline price.');assert.equal(noise.differs,false);
assert.equal(labels.describe({quote:{...quote,price:25387.4},chart:{...chart,interval:'1d',close:25387.400000004},money}).comparison,'The chart and the headline show the same daily bar.');
assert.ok(labels.describe({quote,chart:{...chart,close:1367.01},money}).differs,'a one-paisa gap is still reported');

// Before the quote board answers, a daily bar is named by date, never by 05:30 IST.
assert.equal(labels.chartOnlyNote({interval:'1d',source_time:'2026-11-19T00:00:00.000Z'}),'Chart close only · bar dated 19 Nov 2026 · not an independent live quote');
assert.ok(!labels.chartOnlyNote({interval:'1wk',source_time:'2026-11-16T00:00:00.000Z'}).includes('05:30'));
assert.equal(labels.chartOnlyNote({interval:'15m',source_time:'2026-11-19T06:15:00.000Z'}),'Chart close only · bar starting 19 Nov 2026, 11:45 IST · not an independent live quote');
assert.equal(labels.chartOnlyNote({interval:'1d'}),'Chart close only · not an independent live quote');
assert.equal(labels.chartOnlyNote(null),'Chart close only · not an independent live quote');

// A previous-session daily bar is not called forming.
const old=labels.describe({quote:{...quote,source_at_utc:'2026-11-16T00:00:00+00:00',feed_health:{status:'previous_session_bar'}},chart,money});
assert.ok(!old.headline.includes('still forming')&&old.headline.includes('daily bar dated 16 Nov 2026'));

// Missing pieces never invent a value or a comparison.
assert.equal(labels.describe({quote:null,chart,money}).headline,null);
assert.equal(labels.describe({quote:null,chart,money}).comparison,null);
assert.equal(labels.describe({quote,chart:null,money}).chart,null);
assert.equal(labels.describe({quote,chart:null,money}).comparison,null);
assert.equal(labels.describe({quote:{...quote,status:'unavailable'},chart,money}).headline,null);
assert.equal(labels.describe({quote:{...quote,price:null},chart,money}).headline,null);
assert.equal(labels.describe({quote,chart:{...chart,close:NaN},money}).chart,null);
assert.equal(labels.describe({}).headline,null);

// Wording: no claim of live, real-time or verified data.
for(const text of [both.headline,both.chart,both.comparison])assert.ok(!/\blive\b|real-time|verified close|exchange price/i.test(text.replace('close unverified','').replace('not an exchange tick','')),text);
console.log('Price label checks passed: headline basis, chart bar, explicit difference, forming bar and missing data.');
