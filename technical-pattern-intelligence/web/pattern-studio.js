/* Pattern radar: inspect real detections instead of a wall of labels. */
(() => {
  const lab=PatternLensPatternLab,q=s=>document.querySelector(s),esc=lab.escape;
  let payload=null,view=null,selected=null,scope='',displayed=12;
  const panel=q('#patterns-panel');
  panel.innerHTML=`<header class="radar-heading"><div><p class="eyebrow">PRICE ACTION RADAR</p><h2>Read the formation.</h2></div><span class="radar-indicator" title="Engine evidence, not an AI probability">RULES</span></header>
    <div class="radar-controls"><label>Review window<select id="radar-window"><option value="20">Last 20 candles</option><option value="50">Last 50 candles</option><option value="100">Last 100 candles</option></select></label><label>Pattern family<select id="radar-family"><option value="candles">Candle combinations</option><option value="structures">Chart structures</option></select></label></div>
    <div id="radar-counts" class="radar-counts"></div><div class="pattern-navigation"><button type="button" id="radar-older">← Older match</button><span id="radar-position"></span><button type="button" id="radar-newer">Newer match →</button></div><div id="radar-selected"></div>
    <div class="radar-list-heading"><h3>Detection journal</h3><span id="radar-total"></span></div>
    <div id="radar-journal" aria-label="Detected patterns"></div><button type="button" id="radar-more" hidden>Show more detections</button>
    <p class="radar-boundary">Rule fit is not recognition accuracy or a forecast. Shared candles are not independent votes.</p>`;
  const tape=document.createElement('div');tape.className='pattern-tape';tape.setAttribute('aria-label','Recent pattern timeline');
  q('.chart-toolbar').after(tape);
  const caption=document.createElement('div');caption.id='pattern-focus-caption';caption.className='pattern-focus-caption';
  q('#chart').before(caption);
  function date(item){return candleLabel(payload.chart.candles[item.end].time,payload.analysis.interval);}
  function getSelected(){return view?.items.find(i=>i.id===selected)||null;}
  function syncEnabled(){
    const ready=payload&&!state.busy&&q('#symbol').value.trim().toUpperCase()===payload.analysis.symbol&&q('#interval').value===payload.analysis.interval&&state.chartKey===`${payload.analysis.symbol}:${payload.analysis.interval}:${q('#period').value}`;
    panel.classList.toggle('radar-paused',!ready);
    panel.querySelectorAll('button[data-pattern-id],#radar-focus').forEach(b=>b.disabled=!ready);
    tape.querySelectorAll('button').forEach(b=>b.disabled=!ready);
    if(view){const position=view.closed.findIndex(i=>i.id===selected);q('#radar-older').disabled=!ready||!view.closed.length||position>=view.closed.length-1;q('#radar-newer').disabled=!ready||position<=0;}
    return ready;
  }
  function select(id,frame=true,initial=false){
    const item=view?.items.find(i=>i.id===id);if(!item||(!syncEnabled()&&!initial))return;
    selected=id;state.selectedKey=lab.key(item.event);state.selectedSnapshotRef=null;state.selectedTransition=false;
    updatePatternSelection(payload);
    if(frame)q('#show-pattern').click();
    renderInspector();renderJournal();renderTape();scheduleOverlay();
  }
  function renderInspector(){
    const item=getSelected();
    const expanded=q('.pattern-checks')?.open||false;
    const position=view.closed.findIndex(i=>i.id===selected);
    q('#radar-position').textContent=position<0?'':`${position+1} / ${view.closed.length}`;
    q('#radar-older').disabled=!view.closed.length||position>=view.closed.length-1;
    q('#radar-newer').disabled=position<=0;
    if(!item){q('#radar-selected').innerHTML='<div class="radar-empty"><span>⌁</span><h3>No formation to force.</h3><p>No recognizer matched this review window. Try a longer window or another timeframe. No synthetic detection is inserted.</p></div>';caption.textContent='No selected pattern · choose a longer review window if needed.';return;}
    const info=lab.inspection(item,payload),direction=item.tone==='neutral'?'Neutral':item.tone==='bullish'?'Bullish':'Bearish';
    const score=info.fit==null?'—':info.fit;
    q('#radar-selected').innerHTML=`<article class="pattern-spotlight ${item.tone}"><div class="spotlight-meta"><span>${esc(item.forming?'FORMING · UNVERIFIED':'HISTORICAL DETECTION')}</span><span>${esc(date(item))}</span></div><div class="spotlight-title"><h3>${esc(item.name)}</h3><span class="pattern-direction">${direction==='Bullish'?'↗':direction==='Bearish'?'↘':'↔'} ${direction}</span></div>
      <div class="spotlight-chart">${lab.miniature(item,payload.chart.candles)}</div><div class="spotlight-scale"><span>${item.end-item.start>35?'Recent section of the source structure':'Earlier context → highlighted combination'}</span><b>${esc(item.exact?`${item.end-item.start+1} ${item.end===item.start?'bar':'bars'}`:'Unresolved span')}</b></div>
      <div class="pattern-fit"><span>Heuristic rule fit</span><strong>${score}<small>/100</small></strong><span class="pattern-state ${esc(item.state.kind)}">${esc(item.state.text)}</span></div><div class="fit-track" aria-hidden="true"><i style="width:${info.fit==null?0:Math.max(0,Math.min(100,info.fit))}%"></i></div>
      <button type="button" id="radar-focus">Frame original candles <span>↗</span></button>
      <details class="pattern-checks"${expanded?' open':''}><summary>Why this matches</summary><div class="pattern-check-list">${info.checks.map(c=>`<div><i class="${esc(c.tone)}">${c.tone==='pass'?'✓':c.tone==='conflict'?'!':'·'}</i><span>${esc(c.label)}<strong>${esc(c.value)}</strong></span></div>`).join('')}</div><p>${esc(info.shape)}</p>${info.boundary?`<p>Range review trigger: ${esc(number(info.boundary.follow))} · invalidation: ${esc(number(info.boundary.invalid))}. ${esc(info.boundary.note)}</p>`:''}</details>
      <p class="pattern-state-note">${item.forming?'This final supplied candle can change. No completed-pattern or success claim is made.':item.event.source==='price_structure'?'Geometry is frozen at first recognition; the lifecycle state includes later completed-close observations. The preview shows the recognition span, not a retrospective price forecast.':item.state.kind==='follow_through'?'A later historical close met the review rule. That is not a profitable-trade result or a forecast.':item.state.kind==='invalidated'?'A later historical close breached the review boundary. This failure stays visible.':'Shape completion and future direction are separate questions.'}</p></article>`;
    q('#radar-focus').addEventListener('click',()=>select(item.id,true));
    caption.innerHTML=`<span class="focus-dot ${item.tone}"></span><strong>${esc(item.name)}</strong><span>${esc(info.combination)} · ${esc(date(item))}</span><span class="focus-state">${esc(item.state.text)}</span>`;
    syncEnabled();
  }
  function card(item){return `<button type="button" class="pattern-journal-card ${item.tone}${item.id===selected?' selected':''}" data-pattern-id="${esc(item.id)}" aria-label="Inspect ${esc(item.name)} on ${esc(date(item))}" aria-pressed="${item.id===selected}"><div class="journal-thumbnail">${lab.miniature(item,payload.chart.candles,{width:130,height:54})}</div><span class="journal-copy"><strong>${esc(item.name)}</strong><small>${esc(date(item))} · ${item.exact?`${item.end-item.start+1} ${item.end===item.start?'bar':'bars'}`:'Detection only'}</small></span><span class="journal-status ${esc(item.state.kind)}">${esc(item.forming?'Unverified':item.state.text)}</span></button>`;}
  function renderJournal(){
    q('#radar-total').textContent=`${view.closed.length} historical · ${view.forming.length} unverified`;
    const rows=view.closed.slice(0,displayed);
    q('#radar-journal').innerHTML=(view.forming.length?`<details class="forming-drawer"><summary>Last supplied candle · ${view.forming.length} unverified ${view.forming.length===1?'match':'matches'}</summary>${view.forming.map(card).join('')}</details>`:'')+rows.map(card).join('');
    q('#radar-more').hidden=displayed>=view.closed.length;
    syncEnabled();
  }
  function renderTape(){
    const byBar=new Map();
    for(const item of view.closed)if(!byBar.has(item.end))byBar.set(item.end,item);
    tape.innerHTML=`<span class="tape-label">RECENT PATTERNS <small>${view.windowSize} candles</small></span>`+[...byBar.values()].slice(0,10).map(item=>`<button type="button" class="${item.tone}${item.id===selected?' selected':''}" data-pattern-id="${esc(item.id)}"><span>${esc(date(item))}</span><strong>${esc(item.name)}</strong></button>`).join('')+(!byBar.size?'<span class="tape-empty">No historical detections in this window.</span>':'');
    syncEnabled();
  }
  function render(next){
    payload=next;
    const nextScope=`${payload.analysis.symbol}:${payload.analysis.interval}:${q('#period').value}`;
    const changed=scope!==nextScope;scope=nextScope;
    view=lab.build(payload,q('#radar-window').value,q('#radar-family').value);
    const previous=selected;
    selected=lab.resolveSelection(view,changed?null:selected)?.id||null;
    q('#radar-counts').innerHTML=[['bullish','Bullish',view.counts.bullish],['bearish','Bearish',view.counts.bearish],['neutral','Neutral',view.counts.neutral]].map(([tone,label,count])=>`<div class="${tone}"><span>${label}</span><strong>${count}</strong></div>`).join('');
    renderInspector();renderJournal();renderTape();
    // Initial spotlight is real engine evidence. Polls never steal the user's zoom.
    if((changed||selected!==previous)&&selected)select(selected,false,true);
    else if(!selected&&state.selectedKey===previous){state.selectedKey='';updatePatternSelection(payload);scheduleOverlay();}
  }
  panel.addEventListener('click',event=>{const b=event.target.closest('[data-pattern-id]');if(b)select(b.dataset.patternId);});
  tape.addEventListener('click',event=>{const b=event.target.closest('[data-pattern-id]');if(b)select(b.dataset.patternId);});
  q('#radar-more').addEventListener('click',()=>{displayed+=12;renderJournal();});
  for(const [selector,delta] of [['#radar-older',1],['#radar-newer',-1]])q(selector).addEventListener('click',()=>{
    const current=view.closed.findIndex(i=>i.id===selected),target=view.closed[current+delta];if(target)select(target.id,true);
  });
  for(const id of ['#radar-window','#radar-family'])q(id).addEventListener('change',()=>{displayed=12;render(payload);const first=view.preferred;if(first)select(first.id,false);});
  q('#scan-form').addEventListener('input',syncEnabled);q('#scan-form').addEventListener('change',syncEnabled);
  function draw(ctx){
    if(!view||!payload||!q('#radar-markers')?.checked)return;
    const bars=payload.chart.candles,range=state.chart.timeScale().getVisibleLogicalRange();if(!range)return;
    const byBar=new Map();for(const item of view.closed)if(!byBar.has(item.end))byBar.set(item.end,item);
    const width=q('#chart').clientWidth-90,height=q('#chart').clientHeight-28;
    ctx.save();ctx.beginPath();ctx.rect(0,0,width,height);ctx.clip();
    for(const item of byBar.values()){
      if(item.end<range.from||item.end>range.to)continue;
      const bar=bars[item.end],x=state.chart.timeScale().timeToCoordinate(bar.time);
      const y=state.series.candles.priceToCoordinate(item.tone==='bearish'?bar.high:bar.low);
      if(x==null||y==null)continue;
      const color=item.tone==='bullish'?'#55c9a7':item.tone==='bearish'?'#ef726b':'#d9b768';
      ctx.fillStyle=color;ctx.beginPath();ctx.arc(x,y+(item.tone==='bearish'?-9:9),item.id===selected?4:2.5,0,Math.PI*2);ctx.fill();
    }
    ctx.restore();
  }
  q('#indicator-controls').insertAdjacentHTML('beforeend','<label><input type="checkbox" id="radar-markers" checked> Pattern dots</label>');
  q('#radar-markers').addEventListener('change',scheduleOverlay);
  function pickAt(index){const item=view?.items.find(i=>i.end===index);if(!item)return false;select(item.id,false);return true;}
  window.PatternLensPatterns={render,draw,select,pickAt,selected:getSelected,syncEnabled};
  if(state.payload)render(state.payload);
})();
