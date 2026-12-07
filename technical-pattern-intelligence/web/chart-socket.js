/* WebSocket chart delivery. The upstream remains periodic REST candles. */
(function(root,factory){
  const api=factory();
  if(typeof module==='object'&&module.exports)module.exports=api;
  else root.PatternLensSocket=api;
})(typeof window!=='undefined'?window:globalThis,function(){
  const protocol='patternlens.chart.v1';
  function sameScope(a,b){return !!a&&!!b&&['symbol','period','interval','seconds'].every(key=>a[key]===b[key]);}
  function validChart(scope,message,sequence){
    const payload=message?.payload;
    return message?.protocol===protocol&&message.type==='chart'&&sameScope(scope,message.subscription)&&
      Number.isInteger(message.sequence)&&message.sequence>sequence&&
      payload?.analysis?.symbol===scope.symbol&&payload.analysis.interval===scope.interval&&
      payload.analysis.workspace_snapshot?.symbol===scope.symbol&&
      payload.analysis.workspace_snapshot.interval===scope.interval&&
      Array.isArray(payload.chart?.candles)&&payload.chart.candles.length>0;
  }
  class ChartSocket{
    constructor(options){
      this.options=options;this.Socket=options.Socket||globalThis.WebSocket;
      this.schedule=options.schedule||((fn,delay)=>setTimeout(fn,delay));
      this.cancel=options.cancel||(timer=>clearTimeout(timer));
      this.now=options.now||Date.now;this.generation=0;this.scope=null;this.socket=null;
      this.retry=null;this.watch=null;this.attempts=0;this.sequence=0;this.blockedKey=null;
      this.status='Socket paused';
    }
    key(scope){return JSON.stringify(scope);}
    get active(){return !!this.socket||this.retry!==null;}
    setStatus(value){this.status=value;this.options.onStatus?.(value);}
    resetRetry(){this.blockedKey=null;this.attempts=0;}
    stop(){
      this.generation++;this.cancel(this.retry);this.cancel(this.watch);this.retry=this.watch=null;
      const socket=this.socket;this.socket=null;socket?.close();
      this.setStatus('Socket paused');
    }
    start(scope){
      if(this.blockedKey===this.key(scope)){this.setStatus('Socket unavailable · HTTP fallback');return false;}
      if(this.active&&sameScope(this.scope,scope))return true;
      this.stop();this.scope={...scope};this.attempts=0;this.connect();return true;
    }
    connect(){
      const generation=++this.generation;this.sequence=0;
      const query=new URLSearchParams({period:this.scope.period,interval:this.scope.interval,seconds:String(this.scope.seconds)});
      this.setStatus(this.attempts?'Socket reconnecting…':'Socket connecting…');
      let socket;
      try{socket=new this.Socket(`${this.options.baseUrl}/ws/chart/${encodeURIComponent(this.scope.symbol)}?${query}`);}
      catch{this.disconnected(generation);return;}
      this.socket=socket;this.opened=false;this.expectedDelay=this.scope.seconds*1000;this.lastSeen=this.now();this.watchConnection(generation);
      socket.onopen=()=>{if(generation!==this.generation)return;this.opened=true;this.cancel(this.watch);this.lastSeen=this.now();this.setStatus('Socket connected · awaiting chart');this.watchConnection(generation);};
      socket.onmessage=event=>{
        if(generation!==this.generation)return;
        let message;try{message=JSON.parse(event.data);}catch{return;}
        if(!message||typeof message!=='object'||message.protocol!==protocol)return;
        if(!sameScope(this.scope,message.subscription))return;
        this.lastSeen=this.now();
        if(validChart(this.scope,message,this.sequence)){
          this.sequence=message.sequence;this.attempts=0;
          const delay=Number(message.next_refresh_seconds);this.expectedDelay=(Number.isFinite(delay)?Math.max(this.scope.seconds,Math.min(300,delay)):this.scope.seconds)*1000;
          const status=message.payload.analysis.market_cache?.status;
          this.setStatus(status==='archived_preview'?'Socket connected · offline archive':status==='stale_cache_fallback'?'Socket connected · saved data / refresh failed':'Socket connected · REST candle updates');
          this.options.onPayload?.(message.payload,message);
        }else if(message.type==='error'&&sameScope(this.scope,message.subscription)){
          const delay=Number(message.retry_in_seconds);this.expectedDelay=(Number.isFinite(delay)?Math.max(this.scope.seconds,Math.min(300,delay)):this.scope.seconds)*1000;
          this.setStatus(`Socket connected · data unavailable · retry ${message.retry_in_seconds}s`);
          this.options.onError?.('Data refresh failed. Any previous chart remains historical.');
        }
      };
      socket.onerror=()=>{ /* close event owns retries, avoiding duplicate reconnects */ };
      socket.onclose=()=>this.disconnected(generation);
    }
    watchConnection(generation){
      this.watch=this.schedule(()=>{
        if(generation!==this.generation)return;
        // A healthy default subscription emits every 60s, up to 300s.
        // Keep a strict handshake deadline but allow the agreed data cadence.
        const silenceLimit=this.opened?Math.max(45000,this.expectedDelay+45000):45000;
        if(this.now()-this.lastSeen>silenceLimit){this.socket?.close();return;}
        this.watchConnection(generation);
      },15000);
    }
    disconnected(generation){
      if(generation!==this.generation)return;
      this.socket=null;this.cancel(this.watch);this.watch=null;
      this.attempts++;
      this.options.onDisconnect?.();
      if(this.attempts>=3){
        this.blockedKey=this.key(this.scope);this.retry=null;
        this.setStatus('Socket unavailable · HTTP fallback');return;
      }
      const delay=1000*2**this.attempts;
      this.setStatus(`Socket reconnect in ${delay/1000}s · previous chart historical`);
      this.retry=this.schedule(()=>{this.retry=null;if(generation===this.generation)this.connect();},delay);
    }
  }
  return {ChartSocket,sameScope,validChart,protocol};
});
