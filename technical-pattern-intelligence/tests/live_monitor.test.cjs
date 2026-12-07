const assert=require('node:assert/strict');
const live=require('../web/live-monitor.js');
function payload(time=1000,close=100,volume=10,symbol='BTC-USD',status='refreshed'){
 return {analysis:{symbol,interval:'3m',market_cache:{status,provider_observed_at_utc:'2026-10-31T10:00:00Z'},
  data_assurance:{latest_lifecycle:{state:'forming'},missing_slots:0}},
  chart:{candles:[{time,open:99,high:102,low:98,close}],volume:[{value:volume}]}};
}
const first=live.observation(payload());
assert.equal(live.change(null,first).kind,'initial');
assert.equal(live.change(first,live.observation(payload())).kind,'unchanged','delivery alone is not a source update');
assert.equal(live.change(first,live.observation(payload(1000,100,11))).kind,'revised','volume-only changes count');
assert.equal(live.change(first,live.observation(payload(1000,101))).kind,'revised');
assert.equal(live.change(first,live.observation(payload(1180))).kind,'new');
assert.equal(live.change(first,live.observation(payload(820))).kind,'regressed');
assert.equal(live.change(first,live.observation(payload(1180,100,10,'BTC-USD','stale_cache_fallback'))).kind,'saved','saved data is never presented as a fresh update');
assert.equal(live.change(first,live.observation(payload(1180,100,10,'RELIANCE.NS'))).kind,'initial');
assert.equal(live.observation(payload(1000,NaN)),null);
assert.equal(live.observation({}),null);
for(const status of ['behind_session_clock','future_timestamp','invalid_source_timestamp','refresh_failed','offline_archive']){
 const delayed=payload();delayed.analysis.feed_health={status,note:'Review the source.'};
 assert.equal(live.sourceProblem(delayed.analysis.feed_health),true);
 assert.equal(live.change(first,live.observation(delayed)).kind,'delayed','a new receipt must not make an old source appear live');
}
// After hours (outside the regular NSE clock window) no candle-revision claim is made: not "new", "revised" or "unchanged".
for(const next of [payload(),payload(1000,101),payload(1180)]){
 const closed=payload(1000,100,10,'RELIANCE.NS');closed.analysis.feed_health={status:'outside_regular_clock',note:'Outside the regular NSE weekday clock window; no live freshness verdict.'};
 const prior=live.observation(closed);next.analysis.symbol='RELIANCE.NS';next.analysis.feed_health=closed.analysis.feed_health;
 const result=live.change(prior,live.observation(next));
 assert.equal(result.kind,'closed');assert.ok(/last session/.test(result.label)&&!/revised|New |No candle change/.test(result.label),result.label);
}
assert.equal(live.change(null,live.observation(Object.assign(payload(1000,100,10,'RELIANCE.NS'),{}))).kind,'initial','the first observation is still just an observation');
assert.equal(live.sourceProblem({status:'current_session_bar'}),false);
assert.equal(live.sourceProblem({status:'outside_regular_clock'}),false,'outside-hours is not automatically an outage');
assert.equal(live.receiptLabel(null),null);
assert.equal(live.receiptLabel('invalid'),null);
assert.match(live.receiptLabel('2026-10-31T10:00:00Z'),/15:30:00 IST/);
assert.match(live.receiptLabel('2026-10-31T10:00:00Z'),/2026/,'receipt day/year stays visible on saved data');
assert.deepEqual(live.historyChoices('BTC-USD','1d',[]).map(x=>x[0]),['1mo']);
assert.deepEqual(live.historyChoices('BTC-USD','1h',[]).map(x=>x[0]),['5d','1mo']);
assert.deepEqual(live.historyChoices('BTC-USD','1wk',[]),[]);
const india=[['2y','2 years'],['10y','10 years']];
assert.deepEqual(live.historyChoices('RELIANCE.NS','1d',india),india,'Bitcoin bounds do not restrict Indian research');
console.log('Live monitor checks passed: actual OHLCV revisions, new bars, saved data, source regressions, scope and receipt times.');
