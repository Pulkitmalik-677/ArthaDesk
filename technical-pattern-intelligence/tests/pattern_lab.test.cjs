const assert=require('node:assert/strict');
const lab=require('../web/pattern-lab.js');
const candles=Array.from({length:40},(_,i)=>({time:i,open:100+i,high:102+i,low:99+i,close:101+i}));
const event=(i,name='Bullish Harami',extra={})=>({bar_index:i,chart_time:i,pattern:name,display_name:name,shape_score:.8,
  source:'transparent_rule',expected_direction:1,evidence_span:{start_index:i-1,end_index:i,scope:'pattern_candles'},
  candle_review:{context_compatible:true,prior_trend:{state:'falling'},location:'near_support'},...extra});
const payload={analysis:{detected_signals:[event(38),event(39,'Doji',{expected_direction:0}),event(3),event(45),event(38)]},chart:{candles,inspection:[]}};
let view=lab.build(payload);
assert.equal(view.closed.length,1);assert.equal(view.forming.length,1);assert.equal(view.preferred.end,38);
assert.equal(view.items.length,2);assert.equal(view.forming[0].state.text,'Close unverified');
assert.equal(lab.build(payload,20,'candles','bearish').items.length,0);
assert.equal(lab.build(payload,100).closed.length,2);
const structure=event(37,'Double Bottom',{source:'price_structure',signal_state:'breakout_confirmed',geometry:{start_index:12}});
payload.analysis.detected_signals.push(structure);
assert.equal(lab.build(payload,20,'structures').closed[0].state.text,'Breakout observed');
assert(!lab.build(payload).items.some(i=>i.name==='Double Bottom'));
payload.chart.inspection[38]={st_direction:-1,macd_histogram:2};
const inspection=lab.inspection(view.preferred,payload);
assert.equal(inspection.fit,80);assert.equal(inspection.agreement,false);assert.equal(inspection.macd,true);
assert.equal(inspection.combination,'2-candle combination');assert.equal(inspection.context,'falling');
const svg=lab.miniature(view.preferred,candles);
assert.match(svg,/actual source candles/);assert.match(svg,/<rect/);assert(!svg.includes('NaN'));
assert.match(lab.miniature({...view.preferred,name:'<script>alert(1)</script>'},candles),/&lt;script&gt;/);
assert(!lab.miniature({...view.preferred,name:'<script>'},candles).includes('<script>'));
const uncertain=lab.build({analysis:{detected_signals:[event(38,'Hikkake',{evidence_span:{start_index:38,scope:'detection_candle_only'}})]},chart:{candles}}).items[0];
assert.equal(uncertain.exact,false);assert.match(lab.inspection(uncertain,payload).combination,/unresolved/);
assert.equal(lab.build(null).items.length,0);
assert.equal(lab.stage(event(39,'X',{candle_review:{follow_through:'range_follow_through',confirmation_index:40}}),39).kind,'forming');
assert.equal(lab.stage(event(37,'X',{candle_review:{follow_through:'range_follow_through',confirmation_index:39}}),39).kind,'shape');
assert.equal(lab.stage(event(37,'X',{candle_review:{follow_through:'range_follow_through',confirmation_index:38}}),39).kind,'follow_through');
assert.equal(lab.stage(event(37,'Hikkake',{ta_value:-200}),39).kind,'setup_confirmation');
// A live shape can disappear on revision. The card and overlay must resolve
// to one actual remaining match, not keep a stale key or force a new pattern.
const oldForming=view.forming[0].id;
assert.equal(lab.resolveSelection(view,oldForming).id,oldForming);
const revised=lab.build({...payload,analysis:{detected_signals:[event(38)]}});
assert.equal(lab.resolveSelection(revised,oldForming).id,revised.preferred.id);
assert.equal(lab.resolveSelection(lab.build(null),oldForming),null);
console.log('Pattern lab checks passed: source candles, alias dedupe, closed/forming separation, scope windows, context, reference spans and safe previews.');
