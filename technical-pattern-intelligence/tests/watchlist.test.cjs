const assert=require('node:assert/strict');
const W=require('../web/watchlist.js');

function fakeStorage(initial){
  const data=new Map(initial===undefined?[]:[[W.KEY,initial]]);
  return {data,getItem:key=>data.has(key)?data.get(key):null,setItem:(key,value)=>{data.set(key,String(value));}};
}
const open=storage=>W.createStore(()=>storage);
const symbol=n=>'STOCK'+n+'.NS';

// ---- storage: add, remove, the limit of 20 -------------------------------------------------------
assert.equal(W.KEY,'arthadesk.watchlist.v1');
const disk=fakeStorage();let list=open(disk);
assert.deepEqual(list.symbols(),[]);
assert.equal(list.add('INFY.NS'),'added');assert.equal(list.add('INFY.NS'),'exists');assert.equal(list.add('^NSEI'),'added');assert.equal(list.add('M&M.NS'),'added');
assert.equal(list.add('<img>'),'invalid');assert.equal(list.add(undefined),'invalid');
list.remove('^NSEI');
assert.deepEqual(open(disk).symbols(),['INFY.NS','M&M.NS'],'a new page reads the saved list');
assert.deepEqual(JSON.parse(disk.data.get(W.KEY)).version,1);
list=open(fakeStorage());
for(let i=0;i<20;i++)assert.equal(list.add(symbol(i)),'added');
assert.equal(list.add(symbol(20)),'full');assert.equal(list.symbols().length,20);
list.remove(symbol(0));assert.equal(list.add(symbol(20)),'added');

// ---- corrupt, oversized or hostile stored data is ignored ------------------------------------------
for(const bad of ['{','null','[]','"text"','42','{"version":2,"items":[{"symbol":"INFY.NS"}]}','{"version":1,"items":{}}',
  JSON.stringify({version:1,items:[{symbol:'INFY.NS'}],padding:'x'.repeat(9000)})]){
  assert.deepEqual(open(fakeStorage(bad)).symbols(),[],bad.slice(0,40));
}
const mixed=JSON.stringify({version:1,items:[null,5,{symbol:'<script>'},{symbol:'INFY.NS',seen:'moon',to:'bullish',changed_at:'soon'},{symbol:'INFY.NS'},{symbol:'TCS.NS',seen:'neutral',to:'neutral',changed_at:'2026-12-07T10:00:00Z'},...Array.from({length:40},(_,i)=>({symbol:symbol(i)}))]});
const cleaned=open(fakeStorage(mixed)).list();
assert.equal(cleaned.length,20);
assert.deepEqual(cleaned[0],{symbol:'INFY.NS',seen:null,to:null,changed_at:null});
assert.deepEqual(cleaned[1],{symbol:'TCS.NS',seen:'neutral',to:null,changed_at:null});
// A browser that refuses storage still gets a working list for the page.
const blocked=W.createStore(()=>{throw new Error('SecurityError');});
assert.equal(blocked.add('INFY.NS'),'added');assert.deepEqual(blocked.symbols(),['INFY.NS']);assert.equal(blocked.persistent,false);
const quota=W.createStore(()=>({getItem:()=>null,setItem:()=>{throw new Error('QuotaExceededError');}}));
assert.equal(quota.add('INFY.NS'),'added');assert.deepEqual(quota.symbols(),['INFY.NS']);assert.equal(quota.persistent,false);

// ---- tone change and "Mark as seen" ----------------------------------------------------------------
const seenDisk=fakeStorage();const tones=open(seenDisk);tones.add('INFY.NS');
const at=(band,extra={})=>[{symbol:'INFY.NS',band,scoring:false,...extra}];
const item=()=>tones.list()[0];
tones.observe(at('neutral'),'2026-12-06T09:00:00Z');
assert.equal(item().seen,'neutral');assert.equal(W.flag(item()),null,'the first sight is not a change');
tones.observe(at('bearish',{scoring:true}),'2026-12-07T08:00:00Z');assert.equal(W.flag(item()),null,'a half-scored reading is not compared');
tones.observe(at(null),'2026-12-07T08:30:00Z');assert.equal(item().seen,'neutral','no reading changes nothing');
tones.observe(at('bearish'),'2026-12-07T09:00:00Z');tones.observe(at('bearish'),'2026-12-07T10:00:00Z');
assert.deepEqual(W.flag(item()),{from:'Neutral',to:'Bearish',at:'2026-12-07T09:00:00Z'});
assert.deepEqual(W.flag(open(seenDisk).list()[0]),W.flag(item()),'the flag survives a reload');
tones.markSeen('INFY.NS');assert.equal(W.flag(item()),null);assert.equal(item().seen,'bearish');
tones.observe(at('bearish'),'2026-12-07T11:00:00Z');assert.equal(W.flag(item()),null);
tones.observe(at('bullish'),'2026-12-07T12:00:00Z');tones.observe(at('bearish'),'2026-12-07T13:00:00Z');
assert.equal(W.flag(item()),null,'back to the band last seen clears the flag');

// ---- overview states ---------------------------------------------------------------------------------
const row=(over={})=>({symbol:'INFY.NS',name:'Infosys',price:1520.5,change_percent:-1.25,price_date:'2026-12-07',band:'bullish',score:.234,confidence:.81,
  counted_stories:6,snapshot_id:'a'.repeat(24),scoring:false,latest_pattern:{name:'Hammer',date:'2026-12-04',on_latest_bar:false},reasons:{},reason:null,...over});
const summary=(rows,state='ready')=>({as_of_utc:'2026-12-07T12:00:00Z',model:{state},rows});
const plain={symbol:'INFY.NS',seen:'bullish',to:null,changed_at:null};

const empty=W.overview({items:[],summary:null,phase:'ready'});
assert.ok(empty.includes('data-wl-state="empty"')&&empty.includes('Star a stock to follow it here'));
assert.ok(empty.includes('no accounts, portfolio import, e-mail or push alerts'));
assert.ok(W.overview({items:[plain],summary:null,phase:'loading'}).includes('data-wl-state="loading"'));
assert.ok(W.overview({items:[plain],summary:null,phase:'error'}).includes('data-wl-retry'));

const loaded=W.overview({items:[plain],summary:summary([row()]),phase:'ready'});
for(const text of ['data-wl-state="loaded"','₹1,520.50','-1.3%','Bullish +23.4','81.0%','Hammer','04 Dec 2026','data-wl-open="INFY.NS"','Remove Infosys from watchlist','1 of 20','<summary data-focus-key="wl-table">Show as table</summary>'])assert.ok(loaded.includes(text),text);
assert.ok(loaded.includes('Infosys news tone Bullish, score +23.4 on a scale from -100 to +100; Neutral is between -15 and +15.'));
assert.ok(loaded.includes('data-x="123.4"'));assert.equal(W.barX(-1),0);assert.equal(W.barX(.15),115);assert.equal(W.barX(3),200);
for(const svg of loaded.match(/<svg[^>]*>/g))assert.ok(svg.includes('aria-hidden="true"')||(svg.includes('role="img"')&&svg.includes('aria-label=')),svg);
assert.ok(!loaded.includes('Mark as seen'));

const changed=W.overview({items:[{symbol:'INFY.NS',seen:'neutral',to:'bearish',changed_at:'2026-12-07T09:00:00Z'}],summary:summary([row({band:'bearish',score:-.4})]),phase:'ready'});
assert.ok(changed.includes('Tone changed: Neutral to Bearish · 07 Dec 2026'));assert.ok(changed.includes('data-wl-seen="INFY.NS"')&&changed.includes('Mark as seen'));

const off=W.overview({items:[plain],summary:summary([row({band:null,score:null,confidence:null,counted_stories:null,price:null,change_percent:null,price_date:null,latest_pattern:null,
  reasons:{news:'Model not available',price:'No saved price yet. Open the stock to load it.',pattern:'No saved daily bars to read patterns from.'}})],'not_available'),phase:'ready'});
assert.ok(off.includes('Model not available. No sentiment is shown and no other model is used.'));
assert.ok(off.includes('No reading')&&off.includes('No price')&&off.includes('is-muted')&&!off.includes('wl-marker'));
assert.ok(!/[>\s]0\.0%|₹0\.00/.test(off),'a missing value is never shown as zero');

const few=W.overview({items:[plain],summary:summary([row({confidence:null,counted_stories:1,reasons:{confidence:'Too few stories (1 counted, 3 needed)'}})]),phase:'ready'});
assert.ok(few.includes('Too few stories (1 counted, 3 needed)'));
const partial=W.overview({items:[plain,{symbol:'TCS.NS',seen:null,to:null,changed_at:null}],summary:summary([row()]),phase:'ready'});
assert.ok(partial.includes('Reading 1 more'));

const hostile='"><img src=x onerror=alert(1)>';
const bad=W.overview({items:[plain],summary:summary([row({name:hostile,latest_pattern:{name:hostile,date:'2026-12-04',on_latest_bar:true},reasons:{news:hostile}})]),phase:'ready'});
assert.ok(!bad.includes('<img')&&bad.includes('&lt;img src=x onerror=alert(1)&gt;'));
console.log('Watchlist checks passed: storage, limit, corrupt data, tone changes and overview states.');
