const assert=require('node:assert/strict');
const {ChartSocket,validChart,protocol}=require('../web/chart-socket.js');
const scope={symbol:'RELIANCE.NS',interval:'1d',period:'2y',seconds:60};
const payload={analysis:{symbol:scope.symbol,interval:'1d',workspace_snapshot:{symbol:scope.symbol,interval:'1d'},market_cache:{status:'archived_preview'}},chart:{candles:[{close:1}]}};
const message={protocol,type:'chart',sequence:1,subscription:scope,payload};
assert.equal(validChart(scope,message,0),true);
assert.equal(validChart(scope,message,1),false);
assert.equal(validChart({...scope,symbol:'INFY.NS'},message,0),false);
assert.equal(validChart({...scope,period:'10y'},message,0),false);
assert.equal(validChart(scope,{...message,sequence:1.5},0),false);
assert.equal(validChart(scope,{...message,payload:{...payload,chart:{candles:[]}}},0),false);
class FakeSocket{static all=[];constructor(url){this.url=url;FakeSocket.all.push(this);}close(){this.closed=true;this.onclose?.();}}
const timers=[],received=[],errors=[],statuses=[];
const client=new ChartSocket({Socket:FakeSocket,baseUrl:'ws://127.0.0.1:8030',schedule:(fn,ms)=>{timers.push({fn,ms});return timers.length;},cancel:()=>{},onPayload:p=>received.push(p),onError:e=>errors.push(e),onStatus:s=>statuses.push(s)});
client.start(scope);let socket=FakeSocket.all.at(-1);
assert.match(socket.url,/RELIANCE.NS\?period=2y/);
socket.onopen();socket.onmessage({data:'null'});socket.onmessage({data:'{bad'});
socket.onmessage({data:JSON.stringify(message)});socket.onmessage({data:JSON.stringify(message)});
assert.equal(received.length,1);assert.match(client.status,/offline archive/);
socket.onmessage({data:JSON.stringify({...message,sequence:2,subscription:{...scope,symbol:'INFY.NS'}})});
assert.equal(received.length,1);
client.stop();socket.onmessage({data:JSON.stringify({...message,sequence:3})});assert.equal(received.length,1);
client.start(scope);socket=FakeSocket.all.at(-1);
socket.onmessage({data:JSON.stringify({protocol,type:'error',subscription:scope,retry_in_seconds:120})});assert.equal(errors.length,1);
for(let i=0;i<3;i++){FakeSocket.all.at(-1).onclose();if(i<2)timers.at(-1).fn();}
assert.equal(client.active,false);assert.match(client.status,/HTTP fallback/);
assert.equal(client.start(scope),false);
client.resetRetry();assert.equal(client.start(scope),true);client.stop();
// Exercise elapsed time and timer cancellation, rather than invoking callbacks
// out of order. A 45s fixed watchdog used to kill healthy 60s subscriptions.
function clockHarness(subscription=scope){
  let now=0,nextId=0;const queue=new Map(),updates=[],failures=[];
  const connection=new ChartSocket({Socket:FakeSocket,baseUrl:'ws://127.0.0.1:8030',
    now:()=>now,schedule:(fn,delay)=>{const id=++nextId;queue.set(id,{at:now+delay,fn});return id;},
    cancel:id=>queue.delete(id),onPayload:value=>updates.push(value),onError:value=>failures.push(value)});
  connection.start(subscription);const transport=FakeSocket.all.at(-1);
  function advanceTo(target){
    assert.ok(target>=now,'test clock must not regress');
    let turns=0;
    while(true){
      const next=[...queue.entries()].filter(([,timer])=>timer.at<=target)
        .sort((a,b)=>a[1].at-b[1].at||a[0]-b[0])[0];
      if(!next)break;
      assert.ok(++turns<1000,'timer scheduling must remain bounded');
      queue.delete(next[0]);now=next[1].at;next[1].fn();
    }
    now=target;
  }
  const send=value=>transport.onmessage({data:JSON.stringify(value)});
  return {connection,transport,advanceTo,send,updates,failures,queue};
}

// A connection that never opens must not suppress fallback indefinitely.
const handshake=clockHarness();
handshake.advanceTo(45000);assert.notEqual(handshake.transport.closed,true);
handshake.advanceTo(60000);assert.equal(handshake.transport.closed,true);
assert.match(handshake.connection.status,/reconnect/);handshake.connection.stop();
assert.equal(handshake.queue.size,0,'stop cancels pending reconnect/watchdog timers');

// Default 60s deliveries survive the former 45s disconnect boundary repeatedly.
const cadence=clockHarness();cadence.transport.onopen();cadence.send(message);
cadence.advanceTo(60000);assert.notEqual(cadence.transport.closed,true);
cadence.send({...message,sequence:2});
cadence.advanceTo(120000);assert.notEqual(cadence.transport.closed,true);
cadence.send({...message,sequence:3});assert.equal(cadence.updates.length,3);
// Healthy cadence tolerance is bounded: eventual genuine silence reconnects.
cadence.advanceTo(225000);assert.notEqual(cadence.transport.closed,true);
cadence.advanceTo(240000);assert.equal(cadence.transport.closed,true);
assert.match(cadence.connection.status,/reconnect/);cadence.connection.stop();

// A declared 300s provider retry can recover on the same connection.
const backoff=clockHarness();backoff.transport.onopen();
backoff.send({protocol,type:'error',subscription:scope,retry_in_seconds:300});
backoff.advanceTo(300000);assert.notEqual(backoff.transport.closed,true);
assert.equal(backoff.failures.length,1);
backoff.send({...message,next_refresh_seconds:300});
backoff.advanceTo(600000);assert.notEqual(backoff.transport.closed,true);
backoff.send({...message,sequence:2,next_refresh_seconds:300});
assert.equal(backoff.updates.length,2);
backoff.advanceTo(945000);assert.notEqual(backoff.transport.closed,true);
backoff.advanceTo(960000);assert.equal(backoff.transport.closed,true);
assert.match(backoff.connection.status,/reconnect/);backoff.connection.stop();

// The largest supported subscription also survives while awaiting its first bar.
const slowScope={...scope,seconds:300},slow=clockHarness(slowScope);
slow.transport.onopen();slow.advanceTo(300000);
assert.notEqual(slow.transport.closed,true);
slow.send({...message,subscription:slowScope});assert.equal(slow.updates.length,1);
slow.connection.stop();assert.equal(slow.queue.size,0);
console.log('Chart socket checks passed: scope fencing, stale frames, reconnect/fallback, 60s cadence, 300s retry, bounded silence and cancelled timers.');
