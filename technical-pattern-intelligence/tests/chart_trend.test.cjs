const assert=require('node:assert/strict');
const trend=require('../web/chart-trend.js');
assert.equal(trend.style(1).color,'#22c55e');
assert.equal(trend.style(-1).color,'#ef5350');
assert.equal(trend.style(1).label,'Bullish');
assert.equal(trend.style(-1).label,'Bearish');
for(const direction of [0,null,undefined,NaN,Infinity,'1']){
  assert.equal(trend.style(direction).label,'Unavailable');
  assert.equal(trend.style(direction).color,'#94a3b8');
}
assert.ok(Object.isFrozen(trend.style(1)));
console.log('Supertrend display checks passed: green bullish, red bearish, neutral unavailable.');

// As-of candle: the readout on the final supplied candle must name the last historical candle the interpretation uses.
const chart={candles:[{time:100},{time:200},{time:300}],
  inspection:[{st_direction:-1,supertrend:25272},{st_direction:-1,supertrend:25272},{st_direction:1,supertrend:25183.7}]};
const final=trend.asOf(chart,2);
assert.equal(final.finalSupplied,true);
assert.equal(final.scope,'final supplied candle · close unverified');
assert.equal(final.here.label,'Bullish');
assert.equal(final.historical.label,'Bearish','interpretation reads the candle before the final supplied one');
assert.equal(final.historicalTime,200);
assert.equal(final.historicalLine,25272);
assert.equal(final.differs,true,'chart and chat disagree here, so the readout must say why');
const earlier=trend.asOf(chart,1);
assert.equal(earlier.finalSupplied,false);
assert.equal(earlier.scope,'this candle');
assert.equal(earlier.differs,false);
assert.equal(trend.asOf({candles:[{time:1}],inspection:[{st_direction:1}]},0).historical.label,'Unavailable');
assert.equal(trend.asOf(null,0).scope,'this candle');
assert.equal(trend.asOf(chart,2).here.label,'Bullish');
const agree=trend.asOf({candles:[{time:1},{time:2}],inspection:[{st_direction:1},{st_direction:1}]},1);
assert.equal(agree.differs,false);
console.log('Supertrend as-of checks passed: final supplied candle versus last historical candle.');
