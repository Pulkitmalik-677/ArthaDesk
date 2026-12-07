/* Source changes are separate from message delivery and market predictions. */
(function(root,factory){const api=factory();if(typeof module==='object'&&module.exports)module.exports=api;else{root.ArthaLiveMonitor=api;api.mount();}})(typeof globalThis!=='undefined'?globalThis:this,function(){
  function observation(payload){
    const a=payload?.analysis,b=payload?.chart?.candles?.at(-1),volume=payload?.chart?.volume?.at(-1)?.value;
    if(!a||!b||![b.time,b.open,b.high,b.low,b.close,volume].every(Number.isFinite))return null;
    return {scope:a.symbol+':'+a.interval,time:b.time,values:[b.open,b.high,b.low,b.close,volume],
      interval:a.interval,receipt:a.market_cache?.provider_observed_at_utc||null,
      saved:['stale_cache_fallback','archived_preview'].includes(a.market_cache?.status),
      sourceHealth:a.feed_health||null,
      forming:a.data_assurance?.latest_lifecycle?.state==='forming',
      gaps:a.data_assurance?.missing_slots||0};
  }
  function change(previous,current){
    if(!current)return {kind:'unavailable',label:'Waiting for chart data'};
    if(current.saved)return {kind:'saved',label:'Saved chart · fresh source data unavailable'};
    if(sourceProblem(current.sourceHealth))return {kind:'delayed',label:'Source needs review · current market freshness unverified'};
    if(!previous||previous.scope!==current.scope)return {kind:'initial',label:'First source observation'};
    // Outside the regular NSE clock window the backend gives no freshness verdict, so the screen makes no candle-change claim either.
    if(current.sourceHealth?.status==='outside_regular_clock')return {kind:'closed',label:'Outside regular NSE hours · last session’s bars · no candle-change check claimed'};
    if(current.time<previous.time)return {kind:'regressed',label:'Source moved backward · review data'};
    if(current.time>previous.time)return {kind:'new',label:'New '+current.interval+' candle received'};
    if(current.values.some((v,i)=>v!==previous.values[i]))return {kind:'revised',label:'Current candle revised'};
    return {kind:'unchanged',label:'No candle change in this check'};
  }
  function sourceProblem(health){return ['refresh_failed','future_timestamp','behind_session_clock','offline_archive','invalid_source_timestamp'].includes(health?.status);}
  function receiptLabel(value){
    const date=new Date(value);return value&&Number.isFinite(date.getTime())
      ?new Intl.DateTimeFormat('en-IN',{timeZone:'Asia/Kolkata',day:'2-digit',month:'short',year:'numeric',hour:'2-digit',minute:'2-digit',second:'2-digit',hour12:false}).format(date)+' IST':null;
  }
  function historyChoices(symbol,interval,regular){
    if(symbol!=='BTC-USD')return regular||[];
    if(interval==='3m')return [['1d','1 day'],['5d','5 days'],['7d','7 days']];
    if(interval==='1d')return [['1mo','1 month']];
    if(interval==='1h')return [['5d','5 days'],['1mo','1 month']];
    return ['5m','15m','1h','1d'].includes(interval)?[['1d','1 day'],['5d','5 days'],['1mo','1 month']]:[];
  }
  function mount(){
    const status=document.querySelector('#live-source-change'),detail=document.querySelector('#live-source-detail');if(!status||!detail)return;
    let previous=null;
    window.addEventListener('arthadesk:chart',event=>{
      const current=observation(event.detail),result=change(previous,current);
      status.textContent=result.label;status.dataset.state=result.kind;
      const receipt=receiptLabel(current?.receipt);
      detail.dataset.review=String(!!(current?.saved||current?.gaps||sourceProblem(current?.sourceHealth)||result.kind==='regressed'));
      detail.textContent=[receipt?'Provider received '+receipt:'Provider receipt unavailable',sourceProblem(current?.sourceHealth)?current.sourceHealth.note:null,current?.forming?'Latest candle forming; review excludes it':'Latest candle closure unverified',current?.gaps?current.gaps+' missing source slot'+(current.gaps===1?'':'s'):''].filter(Boolean).join(' · ');
      if(current&&!current.saved&&!sourceProblem(current.sourceHealth)&&result.kind!=='regressed')previous=current;
    });
    window.addEventListener('arthadesk:scope',event=>{
      if(previous&&previous.scope!==event.detail.symbol+':'+event.detail.interval){previous=null;status.textContent='Loading selected chart…';detail.textContent='';}
    });
    document.querySelector('#bitcoin-live-test')?.addEventListener('click',()=>document.querySelector('.example[data-symbol="BTC-USD"]')?.click());
    document.querySelector('#refresh-live-chart')?.addEventListener('click',()=>document.querySelector('#scan-form').requestSubmit());
  }
  return {observation,change,receiptLabel,historyChoices,sourceProblem,mount};
});
