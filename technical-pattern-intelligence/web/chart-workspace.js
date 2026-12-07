/* Chart-first terminal composition. Analysis remains a single shared pipeline. */
(() => {
  const q=s=>document.querySelector(s), engine=PatternLensAssistant;
  const escape=text=>String(text??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  let snapshot=null,failed=false,activePanel='patterns';
  const chart=q('.chart-card'),dock=q('#analysis-dock');
  const terminal=document.createElement('div');terminal.className='terminal';
  q('.watch-strip').after(terminal);terminal.append(chart,dock);
  dock.insertAdjacentHTML('afterbegin','<div class="panel-tabs" role="tablist" aria-label="Analysis panel"><button type="button" role="tab" id="patterns-tab" aria-controls="patterns-panel" aria-selected="true">Patterns</button><button type="button" role="tab" id="overview-tab" aria-controls="overview-panel" aria-selected="false">Overview</button><button type="button" role="tab" id="chat-tab" aria-controls="chat-panel" aria-selected="false">Chat <span class="chat-dot"></span></button></div><section id="patterns-panel" role="tabpanel" aria-labelledby="patterns-tab"><p>Loading pattern evidence…</p></section>');
  q('.current-review').id='overview-panel';q('.current-review').setAttribute('role','tabpanel');q('.current-review').setAttribute('aria-labelledby','overview-tab');
  q('.current-review').hidden=true;
  q('#patterns-panel').tabIndex=0;
  q('.evidence-assistant').id='chat-panel';q('.evidence-assistant').setAttribute('role','tabpanel');q('.evidence-assistant').setAttribute('aria-labelledby','chat-tab');q('.evidence-assistant').hidden=true;
  const research=document.createElement('section');research.id='research';research.className='research-view';research.hidden=true;
  research.innerHTML='<div class="view-heading"><p class="eyebrow">RESEARCH DESK</p><h1>Inspect the evidence.</h1><p>Recognition, historical outcomes and limitations — separate from provider price updates.</p></div>';
  terminal.after(research);
  function drawer(title,nodes){const details=document.createElement('details');details.className='research-drawer';const summary=document.createElement('summary');summary.textContent=title;details.append(summary,...nodes);return details;}
  for(const [title,selectors] of [
    ['Trend change & historical outcomes',['.briefing','.setup-card']],
    ['Latest supplied candle · completion unverified',['.live-card']],
    ['Indicator readings',['.summary-grid']],
    ['Pattern evidence & recognised structures',['.analysis-layout']],
    ['Pattern library',['.library-card']],
  ])research.append(drawer(title,selectors.map(q)));
  const toolbar=document.createElement('div');toolbar.className='chart-toolbar';
  toolbar.innerHTML='<button id="frame-latest-five" type="button">Latest 5</button><button id="frame-last-flip" type="button">Trend change</button><button type="button" id="toggle-panel" aria-expanded="true">Hide panel</button>';
  chart.querySelector('.section-title').after(toolbar);
  ['#last-fifty','#zoom-in','#zoom-out'].forEach(s=>toolbar.insertBefore(q(s),q('#toggle-panel')));
  const indicators=drawer('Indicators',[q('#indicator-controls')]);indicators.classList.add('chart-options');toolbar.insertBefore(indicators,q('#toggle-panel'));
  const tools=q('.overlay-controls');
  const preferences=document.createElement('div');preferences.className='view-preferences';
  preferences.innerHTML='<label><input type="checkbox" id="highlight-five"> Highlight last five historical candles</label><label>Chart size <select id="chart-height"><option value="auto">Fit workspace</option><option value="520">Tall</option><option value="760">Extra tall</option></select></label>';
  ['#last-ten','#show-history','#previous-candle','#next-candle'].forEach(s=>preferences.append(q(s)));
  const settings=drawer('Tools & feed',[preferences,tools]);settings.classList.add('chart-options','tool-options');toolbar.insertBefore(settings,q('#toggle-panel'));
  const plotNotes=drawer('Chart notes',[q('#selected-evidence'),q('#chart-note')]);plotNotes.classList.add('chart-notes');chart.append(plotNotes);
  // Long operational prose belongs in notes, not above the plot.
  for(const p of chart.querySelectorAll(':scope > p'))plotNotes.append(p);
  const checks=document.createElement('div');checks.id='technical-checks';checks.className='technical-checks';q('#current-review-title').after(checks);
  const chatFeed=q('#evidence-answers'),chatForm=q('#evidence-question-form');chatFeed.before(q('#assistant-availability'));q('.assistant-prompts').after(chatFeed);chatFeed.after(chatForm);
  function switchPanel(panel){activePanel=panel;for(const name of ['patterns','overview','chat']){q(`#${name}-panel`).hidden=name!==panel;q(`#${name}-tab`).setAttribute('aria-selected',String(name===panel));}if(panel==='chat')q('#evidence-question').focus();}
  q('#patterns-tab').addEventListener('click',()=>switchPanel('patterns'));
  q('#overview-tab').addEventListener('click',()=>switchPanel('overview'));q('#chat-tab').addEventListener('click',()=>switchPanel('chat'));
  q('.panel-tabs').addEventListener('keydown',event=>{if(['ArrowLeft','ArrowRight','Home','End'].includes(event.key)){event.preventDefault();const panels=['patterns','overview','chat'];const panel=event.key==='Home'?'patterns':event.key==='End'?'chat':panels[(panels.indexOf(activePanel)+(event.key==='ArrowRight'?1:2))%3];switchPanel(panel);q(`#${panel}-tab`).focus();}});
  q('#toggle-panel').addEventListener('click',()=>{const hidden=terminal.classList.toggle('panel-hidden');q('#toggle-panel').textContent=hidden?'Show panel':'Hide panel';q('#toggle-panel').setAttribute('aria-expanded',String(!hidden));});
  function route(){
    const view=location.hash==='#knowledge'?'knowledge':location.hash==='#research'?'research':'workspace';
    if(!window.ArthaDesk)q('#news-hub').hidden=true;
    document.body.dataset.view=view;terminal.hidden=view!=='workspace';research.hidden=view!=='research';q('#knowledge').hidden=view!=='knowledge';
    for(const node of [q('.controls-panel'),q('#feed-status'),q('#chart-live-status'),q('.watch-strip')])node.hidden=view==='knowledge';
    q('.model-status').textContent='INDIA · PRICE ACTION + NEWS SENTIMENT';
    q('.topbar nav').querySelectorAll('a').forEach(a=>{if(a.hash===`#${view}`)a.setAttribute('aria-current','page');else a.removeAttribute('aria-current');});
    if(view==='workspace')requestAnimationFrame(()=>{if(typeof state!=='undefined'&&state.chart){state.chart.applyOptions({width:q('#chart').clientWidth,height:q('#chart').clientHeight});scheduleOverlay();}});
  }
  window.addEventListener('hashchange',route);route();
  function showChart(){if(location.hash!=='#workspace')location.hash='workspace';route();}
  q('#show-pattern').addEventListener('click',showChart);
  q('#show-transition').addEventListener('click',showChart);
  q('#frame-last-flip').addEventListener('click',()=>q('#show-transition').click());q('#frame-latest-five').addEventListener('click',()=>focus('latest-five'));
  q('#highlight-five').addEventListener('change',()=>scheduleOverlay());
  q('#chart-height').addEventListener('change',()=>{const height=q('#chart-height').value;terminal.classList.toggle('custom-height',height!=='auto');q('#chart').style.height=height==='auto'?'':`${height}px`;state.chart?.applyOptions({height:q('#chart').clientHeight});scheduleOverlay();});
  document.addEventListener('keydown',event=>{if(event.key==='Escape')toolbar.querySelectorAll('details[open]').forEach(d=>d.open=false);});
  function referenceButton(id,label){return engine.validReference(snapshot,id)?`<button type="button" data-snapshot-ref="${escape(id)}">${escape(label)}</button>`:'';}
  function availability(){
    const busy=typeof state==='undefined'||state.busy;
    const scope=snapshot&&!busy&&q('#symbol').value.trim().toUpperCase()===snapshot.symbol&&q('#interval').value===snapshot.interval&&state.chartKey===`${snapshot.symbol}:${snapshot.interval}:${q('#period').value}`;
    const ready=!!scope&&!busy&&!failed;
    q('#evidence-ask').disabled=!ready||conversation.busy;q('#evidence-ask').textContent=conversation.busy?'Working…':'Send';
    q('.assistant-prompts').querySelectorAll('button').forEach(b=>b.disabled=!ready||conversation.busy);
    q('#assistant-availability').textContent=failed?'Update failed. Previous explanations are historical.':busy?'Loading chart evidence…':!scope?'Load the selected chart to ask a question.':`${snapshot.symbol} · ${snapshot.interval} · historical as of ${snapshot.analysis_as_of} UTC`;
    return ready;
  }
  function renderMessages(){
    const nearBottom=chatFeed.scrollHeight-chatFeed.scrollTop-chatFeed.clientHeight<70;
    chatFeed.innerHTML=conversation.messages.length?conversation.messages.map(turn=>{
      const answer=turn.answer,current=PatternLensConversation.matches(answer,snapshot);
      const sources=answer?[...new Set(answer.facts.flatMap(f=>f.references))]:[];
      return `<div class="chat-user"><span>You</span><p>${escape(turn.question)}</p></div><article class="chat-answer"><span>PatternLens${answer?` · ${answer.method==='ollama_grounded'?'engine evidence, ordered by a local model':'engine evidence'}`:''}</span>${answer?`<p>${escape(answer.introduction)}</p><p class="chat-scope">${escape(answer.scope_notice||'Final supplied candle excluded.')}</p><div class="chat-facts">${answer.facts.map(f=>`<div><strong>${escape(f.title)}</strong><p>${escape(f.text)}</p></div>`).join('')}</div><div class="chat-sources">${current?sources.map(id=>referenceButton(id,engine.validReference(snapshot,id)?.label||'Chart source')).join(''):'<small>Earlier snapshot · chart links paused</small>'}</div><details class="answer-limits"><summary>Scope & limits</summary><p>${escape(answer.warnings.join(' '))}</p><small>${escape(answer.as_of)} UTC · ${escape(answer.symbol)} · ${escape(answer.interval)}</small></details>${answer.model_note?`<p class="chat-notice">${escape(answer.model_note)}</p>`:''}`:turn.error?`<p class="chat-notice">${escape(turn.error)}</p>`:conversation.busy?'<p class="chat-pending">Reading the chart evidence…</p>':'<p class="chat-notice">The chart changed. Ask again on the current evidence.</p>'}</article>`;
    }).join(''):'<div class="chat-welcome"><span class="chat-orbit">⌁</span><h3>Your chart, explained.</h3><p>Ask why momentum disagrees with the trend, inspect the next support zone, or explore what happened in comparable past setups.</p><small>Grounded in the loaded instrument. English only. No invented targets, forecasts or trade advice.</small></div>';
    if(nearBottom||conversation.busy)chatFeed.scrollTop=chatFeed.scrollHeight;
    if(snapshot)availability();
  }
  const conversation=new PatternLensConversation.Conversation({onChange:renderMessages});
  q('#clear-chat').addEventListener('click',()=>conversation.clear());
  fetch('/api/chat/status').then(r=>{if(!r.ok)throw Error();return r.json();}).then(status=>q('#chat-mode').textContent=status.local_model_configured?'Local model optional':'Engine evidence').catch(()=>{q('#chat-mode').textContent='Chat status unavailable';});
  function render(next){
    snapshot=next;failed=false;if(!snapshot)return;
    conversation.setSnapshot(snapshot);
    const review=engine.summary(snapshot),r=snapshot.regime;
    q('#current-review-title').textContent=r?`${engine.direction(r.direction)} trend regime`:'Not enough history';
    q('#regime-asof').textContent=r?`Supertrend state as of the last historical candle, ${snapshot.analysis_as_of} UTC. The final supplied candle is excluded, so the candle readout on it can show a different state.`:'';
    q('#current-review-title').className=r?.direction>0?'st-bullish':r?.direction<0?'st-bearish':'st-unavailable';
    q('#current-review-copy').textContent=r?.macd_aligned===false?'Trend and MACD momentum disagree. Inspect the candle context and reaction zones before treating this as a continuation setup.':r?.macd_aligned===true?'Trend and MACD momentum agree. Agreement describes the current state; it does not establish a trading edge.':'Momentum agreement is unavailable. More history may be needed.';
    const cohort=snapshot.history?.age_matched?.find(c=>c.horizon_bars===5),n=cohort?.cases||0;
    checks.innerHTML=[['Momentum',r?.macd_aligned===true?'Aligned':r?.macd_aligned===false?'Mixed':'Unavailable'],['History',n?`${n} ${n===1?'case':'cases'} · ${n<20?'sparse':'exploratory'}`:'No eligible sample'],['Volume',r?.rolling_vwap_20==null?'VWAP unavailable':'VWAP available'],['Forecast','Not calibrated']].map(([label,text])=>`<div><span>${label}</span><strong>${text}</strong></div>`).join('');
    q('#snapshot-scope').textContent=`Analysis through ${snapshot.analysis_as_of} UTC · ${snapshot.symbol} · ${snapshot.interval}. Final supplied candle excluded. ${snapshot.feed_state==='archived_preview'?'Offline archive, not live.':snapshot.feed_state==='stale_cache_fallback'?'Saved data; refresh failed.':'Source and candle completion remain unverified.'}`;
    q('#sequence-patterns').innerHTML=review.patterns.length?review.patterns.slice(0,3).map(p=>`<div class="sequence-item">${referenceButton(p.reference_id,p.display_name)}<span>${p.span_scope==='detection_candle_only'?'Detection only · setup span unresolved':p.context_aligned===true?'Prior context fits':p.context_aligned===false?'Shape only · context differs':'Context inconclusive'}</span></div>`).join('')+`<small>${review.patterns.length} matches · overlapping labels are not independent votes. Full detail in Research.</small>`:'<p>No matching candle combination in the last-five historical window.</p>';
    q('#current-level-ladder').innerHTML=snapshot.levels.length?snapshot.levels.map(z=>`<div class="ladder-item ${z.role}">${referenceButton(z.reference_id,`${z.label} · ${z.role}`)}<strong>${engine.value(z.lower)}–${engine.value(z.upper)}</strong><span>${z.being_tested?'Inside zone · ':''}${z.tests} observed ${z.tests===1?'test':'tests'}</span></div>`).join(''):'<p>No qualified nearby zone. No target invented.</p>';
    q('#scenario-copy').textContent='Zones are places to inspect a response, not promised destinations. Use Chat to explore the evidence and its limitations.';
    q('.current-review > .eyebrow').textContent='TECHNICAL SNAPSHOT';
    document.querySelectorAll('.example').forEach(b=>b.classList.toggle('selected',b.dataset.symbol===snapshot.symbol));
    renderMessages();availability();scheduleOverlay();
  }
  function focus(id){
    const ref=engine.validReference(snapshot,id);if(!ref||snapshot.snapshot_id!==state.payload?.analysis.workspace_snapshot?.snapshot_id)return;
    showChart();
    state.selectedSnapshotRef={...ref,snapshot_id:snapshot.snapshot_id};state.selectedKey='';state.selectedTransition=false;q('#pattern-select').value='';
    const span=ref.end_index-ref.start_index+1,padding=Math.max(5,Math.min(14,Math.ceil(span/2)));
    setChartRange(Math.max(-.5,ref.kind==='level'?ref.end_index-28:ref.start_index-padding),ref.end_index+(ref.kind==='level'?4:padding));inspectCandle(ref.end_index,true);scheduleOverlay();
  }
  function ask(question){if(!availability()||conversation.busy||!question.trim())return false;switchPanel('chat');conversation.ask(question);return true;}
  dock.addEventListener('click',event=>{const b=event.target.closest('button');if(!b)return;if(b.dataset.snapshotRef)focus(b.dataset.snapshotRef);if(b.dataset.question)ask(b.dataset.question);});
  chatForm.addEventListener('submit',event=>{event.preventDefault();const question=q('#evidence-question').value;if(ask(question))q('#evidence-question').value='';});
  q('#scan-form').addEventListener('change',()=>{conversation.cancel();availability();});q('#scan-form').addEventListener('input',()=>{conversation.cancel();availability();});
  window.PatternLensWorkspace={render,availability,focus,showPanel:switchPanel,failed:()=>{failed=true;conversation.cancel();availability();q('#snapshot-scope').textContent='Update failed. Previous interpretation is historical.';}};
})();
