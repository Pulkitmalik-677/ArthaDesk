/* A single selected stock drives chart, technical discussion and news evidence. */
(() => {
  const q=s=>document.querySelector(s),v=ArthaNewsView,e=v.escape,R=ArthaNewsReader,C=ArthaNewsCharts,W=ArthaWatchlist;
  const watch=W.createStore(()=>window.localStorage);
  let railView='all',watchSummary=null,watchPhase='loading',watchController=null,watchTimer=null;
  const desk=q('.analysis-dock'),news=q('#news-hub');
  let instruments=[],quotes=new Map(),selected=q('#symbol').value,stock=null,pane='technical',newsFilter='all',selectedChart=null;
  let openDial=null,newsController=null,newsGeneration=0,newsBusy=false,answerController=null,quoteBusy=false,searchTimer=null;
  const money=n=>Number.isFinite(n)?new Intl.NumberFormat('en-IN',{maximumFractionDigits:2,minimumFractionDigits:2}).format(n):'—';
  const title=s=>({bullish:'Bullish',bearish:'Bearish',neutral:'Neutral',inconclusive:'Unclear',unavailable:'Not enough news'})[s]||s;
  const signed=n=>Number.isFinite(n)?`${n>0?'+':''}${n.toFixed(1)}`:'—';
  const active=()=>document.body.dataset.view==='workspace'&&!document.hidden;
  const link=(url,label,cls='')=>{const safe=v.safeLink(url);return safe?`<a class="${cls}" href="${e(safe)}" target="_blank" rel="noopener noreferrer">${e(label)} ↗</a>`:e(label);};
  const technical=document.createElement('section');technical.id='technical-pane';technical.className='technical-pane';technical.setAttribute('role','tabpanel');technical.setAttribute('aria-labelledby','desk-technical-tab');
  for(const child of [...desk.children])technical.append(child);
  desk.append(technical);
  const tabs=document.createElement('div');tabs.className='desk-pane-tabs';tabs.setAttribute('role','tablist');tabs.setAttribute('aria-label','Stock analysis');
  tabs.innerHTML=['technical','news','brief'].map((name,i)=>`<button type="button" role="tab" id="desk-${name}-tab" aria-controls="${name==='technical'?'technical-pane':name==='news'?'news-hub':'stock-brief-pane'}" aria-selected="${i===0}" data-desk-pane="${name}">${name==='technical'?'Technical':name==='news'?'News sentiment':'Morning brief'}</button>`).join('');
  desk.prepend(tabs);
  news.className='stock-news-pane';news.setAttribute('role','tabpanel');news.setAttribute('aria-labelledby','desk-news-tab');
  news.innerHTML='<p class="desk-kicker">NEWS SENTIMENT · SELECTED STOCK</p><h2 id="stock-news-title">Today’s news pulse</h2><p class="news-coverage-line" data-coverage-line>'+e(v.coverageLine())+'</p><div id="stock-news-result"><p class="desk-loading">Reading stock-specific news…</p></div><form id="stock-news-question" class="desk-question-form"><label class="sr-only" for="stock-news-question-input">Ask about this stock’s news</label><input id="stock-news-question-input" placeholder="What changed, and what should I check?" maxlength="400" required><button type="submit">Ask</button></form><div id="stock-news-answer" class="desk-answer" aria-live="polite"></div>';
  const briefPane=document.createElement('section');briefPane.id='stock-brief-pane';briefPane.className='stock-brief-pane';briefPane.setAttribute('role','tabpanel');briefPane.setAttribute('aria-labelledby','desk-brief-tab');briefPane.hidden=true;
  const prompts=document.createElement('div');prompts.className='news-prompt-buttons';
  prompts.innerHTML='<button type="button" data-news-prompt="What happened in the latest company news?">What happened?</button><button type="button" data-news-prompt="What should I check next and what details are missing?">What should I check?</button><button type="button" data-news-prompt="Why is the overall news tone like this?">Why this mood?</button><button type="button" data-news-prompt="How stable is this reading if one story is removed?">How stable is it?</button><button type="button" data-news-prompt="Is the coverage mixed or concentrated in one publisher?">Check the coverage</button>';
  q('#stock-news-question').before(prompts);
  desk.append(news,briefPane);
  const rail=document.createElement('aside');rail.className='market-rail';rail.setAttribute('aria-label','Market stocks');
  rail.innerHTML='<h2>Markets</h2><p>Indian stocks & indices</p><p id="news-coverage-line" class="news-coverage-line">'+e(v.coverageLine())+'</p><div class="rail-views" role="group" aria-label="Markets view"><button type="button" data-rail-view="all" aria-pressed="true">All</button><button type="button" data-rail-view="watch" aria-pressed="false">Watchlist</button></div><p id="watch-status" class="watch-status" role="status"></p><div class="market-search"><label class="sr-only" for="market-search">Search stocks</label><input id="market-search" placeholder="Search stocks or symbols" autocomplete="off"></div><div id="market-list" class="market-list" role="list" aria-label="Stocks and indices"><p class="market-empty">Loading instruments…</p></div><footer id="market-board-status">Latest available provider bars.<br>Not exchange-tick quotes.</footer>';
  q('main').before(rail);
  const identity=q('.controls-panel > div');identity.querySelector('h1').id='selected-stock-name';
  const price=document.createElement('div');price.className='selected-price';price.innerHTML='<span id="selected-stock-price">—</span><small id="selected-stock-change"></small><button type="button" id="selected-news-tag" class="selected-news-tag">News · loading</button>';identity.append(price);const headerStar=document.createElement('button');headerStar.type='button';headerStar.id='selected-star';headerStar.className='star';price.append(headerStar);const freshness=document.createElement('p');freshness.id='selected-price-freshness';freshness.className='price-freshness';identity.append(freshness);const basis=document.createElement('div');basis.id='selected-price-basis';basis.className='price-basis';basis.setAttribute('aria-label','Headline price and chart bar close');basis.innerHTML='<p data-basis="headline"></p><p data-basis="chart"></p><p data-basis="comparison"></p>';identity.append(basis);
  function showPane(name){
    pane=['technical','news','brief'].includes(name)?name:'technical';
    technical.hidden=pane!=='technical';news.hidden=pane!=='news';briefPane.hidden=pane!=='brief';
    for(const button of tabs.querySelectorAll('button')){button.setAttribute('aria-selected',String(button.dataset.deskPane===pane));button.tabIndex=button.dataset.deskPane===pane?0:-1;}
  }
  tabs.addEventListener('click',event=>{const button=event.target.closest('[data-desk-pane]');if(button)showPane(button.dataset.deskPane);});
  tabs.addEventListener('keydown',event=>{if(!['ArrowLeft','ArrowRight','Home','End'].includes(event.key))return;event.preventDefault();const names=['technical','news','brief'];showPane(event.key==='Home'?'technical':event.key==='End'?'brief':names[(names.indexOf(pane)+(event.key==='ArrowRight'?1:2))%3]);q(`#desk-${pane}-tab`).focus();});
  q('#selected-news-tag').addEventListener('click',()=>showPane('news'));
  function visibleInstruments(){const query=q('#market-search').value.trim().toLowerCase();return instruments.filter(s=>(railView!=='watch'||watch.has(s.symbol))&&(!query||`${s.symbol} ${s.name}`.toLowerCase().includes(query)));}
  const instrumentName=symbol=>instruments.find(s=>s.symbol===symbol)?.name||symbol;
  function starState(button,symbol){const on=watch.has(symbol),known=instruments.some(s=>s.symbol===symbol);button.hidden=!known;button.dataset.star=symbol;button.textContent=on?'★':'☆';button.classList.toggle('is-on',on);button.setAttribute('aria-pressed',String(on));button.setAttribute('aria-label',(on?'Remove ':'Add ')+instrumentName(symbol)+(on?' from watchlist':' to watchlist'));button.title=button.getAttribute('aria-label');}
  function renderMarket(){
    const items=visibleInstruments();
    q('#market-list').innerHTML=items.length?items.map(item=>{
      const quote=quotes.get(item.symbol),direction=quote?.change_percent>0?'bullish':quote?.change_percent<0?'bearish':'';
      const starred=watch.has(item.symbol),starLabel=`${starred?'Remove':'Add'} ${item.name} ${starred?'from':'to'} watchlist`;
      return `<div role="listitem" class="market-item"><button type="button" class="market-row ${selected===item.symbol?'selected':''}" data-market-symbol="${e(item.symbol)}" aria-label="Open ${e(item.name)}" aria-pressed="${selected===item.symbol}" title="${e(quoteDescription(quote))}"><span><strong>${e(item.name)}</strong><small>${e(item.symbol.replace('.NS',''))}</small></span><span class="market-price">${money(quote?.price)}<small class="${direction}">${quote?.price!=null?signed(quote.change_percent)+'%':quote?.status==='refresh_pending'?'Updating…':quote?.status==='unavailable'?'Unavailable':'Select to load'}</small></span></button><button type="button" class="star ${starred?'is-on':''}" data-star="${e(item.symbol)}" aria-pressed="${starred}" aria-label="${e(starLabel)}" title="${e(starLabel)}">${starred?'★':'☆'}</button></div>`;
    }).join(''):`<p class="market-empty">${railView==='watch'&&!watch.symbols().length?'Star a stock to follow it here.':'No directory match. Use the chart Symbol field for another valid NSE ticker.'}</p>`;
    q('[data-rail-view="watch"]').textContent=`Watchlist (${watch.symbols().length})`;
  }
  function quoteDescription(quote){
    if(!quote)return 'Waiting for the first price check.';
    if(quote.status==='refresh_pending')return 'The price source is updating. The next automatic check will collect it.';
    if(quote.status==='unavailable')return 'Price update unavailable. Check the chart separately.';
    const source=quote.provider_observed_at_utc?'Provider received '+v.time(quote.provider_observed_at_utc):'Latest available daily price bar';
    if(quote.refresh_pending)return 'Updating the source · '+source;
    if(quote.refresh_state==='stale_saved_data'||quote.status==='stale_cache_fallback')return 'Saved price — source refresh failed. '+source;
    if(quote.refresh_state==='offline_saved_data')return 'Archived data. '+source;
    if(ArthaLiveMonitor.sourceProblem(quote.feed_health))return quote.feed_health.note+' '+source;
    if(quote.feed_health?.status==='awaiting_session_bar')return quote.feed_health.note+' '+source;
    const observation=({changed:'price/bar changed at the latest observation',unchanged:'no price/bar change at the latest observation',first_observation:'first observation'})[quote.observation_state]||'provider data may be delayed';
    return source+' · '+observation;
  }
  function renderIdentity(){
    const item=instruments.find(s=>s.symbol===selected),quote=quotes.get(selected);
    q('#selected-stock-name').textContent=item?.name||selected;
    starState(q('#selected-star'),selected);
    const bitcoin=selected==='BTC-USD',index=selected.startsWith('^');
    identity.querySelector('.eyebrow').textContent=(bitcoin?'COINBASE · 24/7 FEED TEST':index?'INDEX':selected.endsWith('.BO')?'BSE':'NSE')+' · '+selected.replace(/\.(NS|BO)$/,'');
    const prefix=bitcoin?'$':index?'':'₹',suffix=index?' pts':'';
    const chart=selectedChart?.symbol===selected?selectedChart:null;
    q('#selected-stock-price').textContent=quote?.price!=null?prefix+money(quote.price)+suffix:chart?prefix+money(chart.close)+suffix:'—';
    q('#selected-stock-change').textContent=quote?.price!=null&&quote.change_percent!=null?signed(quote.change_percent)+'% vs previous daily close':chart?'Last '+chart.interval+' chart candle':'';
    q('#selected-stock-change').className=quote?.change_percent>0?'bullish':quote?.change_percent<0?'bearish':'';
    q('#selected-price-freshness').textContent=quote?quoteDescription(quote):chart?ArthaPriceLabels.chartOnlyNote(chart):'Checking the price source…';
    q('#selected-price-freshness').className=quote?.status==='stale_cache_fallback'||ArthaLiveMonitor.sourceProblem(quote?.feed_health)?'price-freshness stale':'price-freshness';
    const labels=ArthaPriceLabels.describe({quote:bitcoin?null:quote,chart:bitcoin?null:chart,money:n=>prefix+money(n)+suffix});
    for(const key of ['headline','chart','comparison']){const line=q('#selected-price-basis [data-basis="'+key+'"]');line.textContent=labels[key]||'';line.hidden=!labels[key];}
    q('#selected-stock-price').title=labels.headline||'';
    q('#selected-price-basis').classList.toggle('differs',labels.differs===true);
  }
  async function refreshQuotes(){
    if(quoteBusy||!active()||!instruments.length)return;
    const wanted=[selected,...visibleInstruments().slice(0,8).map(s=>s.symbol)].filter(s=>instruments.some(i=>i.symbol===s));
    const symbols=[...new Set(wanted)].slice(0,8);if(!symbols.length)return;
    quoteBusy=true;const controller=new AbortController(),requestedSelection=selected;
    const timeout=setTimeout(()=>controller.abort(),45000);
    try{
      const response=await fetch('/api/market/quotes?symbols='+encodeURIComponent(symbols.join(',')),{signal:controller.signal});
      if(!response.ok)throw Error();
      const data=await response.json();
      for(const row of data.quotes)quotes.set(row.symbol,row);
      renderMarket();renderIdentity();
      const failed=data.quotes.filter(row=>row.status==='unavailable'||row.status==='stale_cache_fallback'||ArthaLiveMonitor.sourceProblem(row.feed_health)).length;
      q('#market-board-status').textContent='Price check '+v.time(data.as_of_utc)+'. '+(failed?failed+' source(s) unavailable or using saved data. ':'')+'Automatic checks every 30s while visible; provider bars are not exchange ticks.';
    }catch{
      q('#market-board-status').textContent='Price refresh failed. Last received values remain visible; the next automatic check will retry.';
      q('#selected-price-freshness').textContent='Refresh failed — showing the last received price. Check its source time.';
      q('#selected-price-freshness').className='price-freshness stale';
    }finally{
      clearTimeout(timeout);quoteBusy=false;
      if(active()&&selected!==requestedSelection&&!symbols.includes(selected))queueMicrotask(refreshQuotes);
    }
  }
  function beginScope(symbol){
    if(selected===symbol&&stock)return;
    selected=symbol;stock=null;selectedChart=null;openDial=null;answerController?.abort();q('#stock-news-answer').textContent='';newsFilter='all';
    q('#selected-news-tag').textContent='News · loading';q('#selected-news-tag').className='selected-news-tag';
    q('#stock-news-title').textContent=(instruments.find(s=>s.symbol===symbol)?.name||symbol)+' · news';
    q('#stock-news-result').innerHTML='<p class="desk-loading">Reading this stock’s latest coverage…</p>';
    briefPane.innerHTML='<p class="desk-loading">Preparing the selected stock’s briefing…</p>';
    renderIdentity();renderMarket();loadNews();
  }
  function selectStock(symbol){
    q('#symbol').value=symbol;q('#symbol').dispatchEvent(new Event('input',{bubbles:true}));
    if(!['#workspace','#news',''].includes(location.hash))location.hash='workspace';
    beginScope(symbol);if(!state.busy)runAnalysis();refreshQuotes();
  }
  rail.addEventListener('click',event=>{const button=event.target.closest('[data-market-symbol]');if(button){if(railView==='watch')setRailView('all');selectStock(button.dataset.marketSymbol);}});

  // ---- watchlist: kept in this browser; the server only receives the symbols to summarise. ----
  const watchView=document.createElement('section');watchView.id='watchlist-view';watchView.hidden=true;watchView.setAttribute('aria-labelledby','watchlist-title');
  q('main').prepend(watchView);
  const watchSymbols=()=>watch.symbols().filter(s=>!instruments.length||instruments.some(i=>i.symbol===s));
  function renderWatch(){
    if(railView!=='watch')return;
    const held=watchView.contains(document.activeElement)?document.activeElement.dataset.focusKey:null;
    const items=watch.list().filter(item=>watchSymbols().includes(item.symbol));
    watchView.innerHTML=W.overview({items,summary:watchSummary,phase:watchPhase,persistent:watch.persistent,tableOpen:watchView.querySelector('#wl-table')?.open});
    if(held)[...watchView.querySelectorAll('[data-focus-key]')].find(node=>node.dataset.focusKey===held)?.focus({preventScroll:true});
  }
  async function loadWatch(){
    clearTimeout(watchTimer);watchController?.abort();
    if(railView!=='watch'||!active()||!instruments.length)return;
    const symbols=watchSymbols();if(!symbols.length){renderWatch();return;}
    const controller=watchController=new AbortController(),timeout=setTimeout(()=>controller.abort(),45000);
    let wait=60000;
    try{
      const response=await fetch('/api/watchlist/summary?symbols='+encodeURIComponent(symbols.join(',')),{signal:controller.signal});
      if(!response.ok)throw Error();
      const data=await response.json();if(controller!==watchController)return;
      watchSummary=data;watchPhase='ready';watch.observe(data.rows,data.as_of_utc);
      if(data.rows.some(row=>row.scoring))wait=6000;
    }catch{if(controller!==watchController)return;watchPhase='error';}
    finally{clearTimeout(timeout);}
    renderWatch();watchTimer=setTimeout(loadWatch,wait);
  }
  function setRailView(view){
    railView=view==='watch'?'watch':'all';watchView.hidden=railView!=='watch';
    for(const button of rail.querySelectorAll('[data-rail-view]'))button.setAttribute('aria-pressed',String(button.dataset.railView===railView));
    q('#watch-status').textContent='';renderMarket();
    if(railView==='watch'){renderWatch();loadWatch();refreshQuotes();window.scrollTo(0,0);}else{clearTimeout(watchTimer);watchController?.abort();}
  }
  function toggleStar(symbol){
    const fromList=rail.contains(document.activeElement);
    const result=watch.has(symbol)?(watch.remove(symbol),'removed'):watch.add(symbol);
    q('#watch-status').textContent=result==='full'?`The watchlist holds ${W.LIMIT} at most. Remove one first.`:result==='removed'?instrumentName(symbol)+' removed from the watchlist.':result==='added'?instrumentName(symbol)+' added to the watchlist.':'';
    renderMarket();renderIdentity();renderWatch();loadWatch();
    if(fromList)rail.querySelector(`[data-star="${CSS.escape(symbol)}"]`)?.focus({preventScroll:true});
  }
  document.addEventListener('click',event=>{const star=event.target.closest('[data-star]');if(star)toggleStar(star.dataset.star);});
  rail.addEventListener('click',event=>{const button=event.target.closest('[data-rail-view]');if(button)setRailView(button.dataset.railView);});
  watchView.addEventListener('click',event=>{
    const seen=event.target.closest('[data-wl-seen]');if(seen){watch.markSeen(seen.dataset.wlSeen);renderWatch();return;}
    if(event.target.closest('[data-wl-retry]')){watchPhase='loading';renderWatch();loadWatch();return;}
    if(event.target.closest('[data-star]'))return;
    const row=event.target.closest('[data-wl-row]');if(row){setRailView('all');selectStock(row.dataset.wlRow);}
  });
  q('#market-search').addEventListener('input',()=>{renderMarket();clearTimeout(searchTimer);searchTimer=setTimeout(refreshQuotes,400);});
  const modelNotice=(m,stories)=>{const work=v.scoringWork(m,stories),pending=work.queued+work.active;
    if(!m||m.state==='ready'&&!work.unfinished)return '';
    const text=m.state==='loading'?'EAF-HAT is loading. No sentiment is shown until it is ready.':m.state==='not_available'?'Model not available. No sentiment is shown and no other model is used.':m.state==='error'?'EAF-HAT could not be loaded. No sentiment is shown and no other model is used.':pending?`EAF-HAT is scoring ${pending} saved ${pending===1?'story':'stories'}. Some stories show no sentiment yet.`:'EAF-HAT has just finished scoring. This view updates shortly.';
    return `<p class="desk-notice" role="status" data-eafhat-state="${e(m.state)}">${e(text)}</p>`;};
  let modelRetryTimer=null;
  const scheduleModelRetry=()=>{clearTimeout(modelRetryTimer);if(!v.scoringWork(stock?.model,stock?.stories).unfinished)return;
    const scope=selected;modelRetryTimer=setTimeout(()=>{if(selected===scope&&!newsBusy&&active())loadNews();},6000);};
  function renderStock(){
    const detailKey=d=>d.id||d.dataset.storyEvidence||d.dataset.readerDetail;
    const expanded=new Set([...news.querySelectorAll('details[open]')].map(detailKey).filter(Boolean)),scroll=news.scrollTop,briefScroll=briefPane.scrollTop;
    // A refresh replaces the markup, so remember which chart control has the keyboard.
    const held=news.contains(document.activeElement)?document.activeElement:null,focusKey=held?.dataset.focusKey,focusDetail=held?.tagName==='SUMMARY'?held.parentElement.id:'';
    const o=stock.overall,score=o.score;
    q('#selected-news-tag').textContent='News · '+title(o.label);q('#selected-news-tag').className='selected-news-tag tone-'+o.label;
    const drivers=stock.explanation.drivers;
const xai=`<details class="stock-xai" id="stock-xai"><summary>Explain the overall sentiment</summary><p>Scored stories have a model tone score and a recency weight. Their contributions add up to the overall score; displayed figures are rounded. Uncertain or unavailable classifications have no vote.</p><div class="xai-formula">${score==null?'No aggregate score: insufficient classified evidence.':`Σ (story weight × story tone) = ${signed(stock.explanation.contribution_sum*100)}/100`}<br>Recency half-life: 12h · Neutral band: −15 to +15</div>${drivers.map(d=>`<div class="xai-driver">${link(d.url,d.title)}<p><span>Story tone ${signed(d.sentiment_score*100)}/100 · weight ${(d.recency_weight*100).toFixed(1)}%</span><strong class="${d.contribution<0?'bearish':'bullish'}">${signed(d.contribution*100)} points</strong></p><div class="driver-track"><i class="${d.contribution<0?'bearish':''}" style="width:${Math.min(100,Math.abs(d.contribution)*100)}%"></i></div></div>`).join('')}<p>Exact additive attribution over the news classifier, not a price-impact model. Exact duplicate headlines count once; differently worded reports may overlap. Neutral stories can have a small signed tone because the score compares positive and negative class scores. Scores and fixed thresholds are not calibrated forecasts.</p></details>`;

    const sourceDetails=`<details class="desk-source-details" id="stock-sources"><summary>Sources, model & limitations</summary><p>Active: ${stock.model.trained_model_available?'EAF-HAT, our entity-aware sentiment model':stock.model.state==='loading'?'EAF-HAT is loading':'EAF-HAT model not available, so no sentiment is shown'}. This model has not been independently validated on live reports. The briefing separates reported facts, reading context and unknown details. Sources are not independently fact-checked.</p>${stock.sources.map(s=>`<div class="desk-source-row"><strong>${e(s.name)}</strong>${e(s.status.replaceAll('_',' '))}${s.content_freshness?.status==='stale_dated_items'?' · stale dated content excluded':''}${s.content_freshness?.status==='undated_items_only'?' · publication time unknown; not included in today’s score':''}</div>`).join('')}<p>Personal research use. Full-article scraping and public redistribution are not enabled.</p></details>`;
    q('#stock-news-result').innerHTML=modelNotice(stock.model,stock.stories)+C.dashboard(stock,openDial)+R.result(stock,xai,sourceDetails,newsFilter);scheduleModelRetry();
    briefPane.innerHTML=R.morning(stock,instruments.find(i=>i.symbol===selected)?.name||selected);
    for(const details of news.querySelectorAll('details'))details.open=expanded.has(detailKey(details));
    news.scrollTop=scroll;briefPane.scrollTop=briefScroll;
    const again=focusKey?[...news.querySelectorAll('[data-focus-key]')].find(node=>node.dataset.focusKey===focusKey):focusDetail?news.querySelector('#'+CSS.escape(focusDetail)+'>summary'):null;
    again?.focus({preventScroll:true});
  }
  async function loadNews(){
    if(!active())return;newsController?.abort();newsController=new AbortController();const own=++newsGeneration,scope=selected;newsBusy=true;
    const requestController=newsController;let timedOut=false;const timeout=setTimeout(()=>{timedOut=true;requestController.abort();},45000);
    try{if(scope==='BTC-USD'){
      q('#selected-news-tag').textContent='News · Indian stocks';q('#selected-news-tag').className='selected-news-tag';
      const notice='<p class="desk-empty">Bitcoin is the 24/7 chart-feed test. Company news sentiment and the morning brief cover the supported Indian stocks and indices. Choose an Indian instrument in Markets to read its news.</p>';
      q('#stock-news-result').innerHTML=notice;briefPane.innerHTML=notice;return;
    }const response=await fetch('/api/news/stock/'+encodeURIComponent(scope),{signal:requestController.signal});if(!response.ok)throw Error('Stock news is temporarily unavailable.');const data=await response.json();if(own!==newsGeneration||selected!==scope)return;if(stock?.brief_id!==data.brief_id){answerController?.abort();q('#stock-news-answer').textContent='';}stock=data;renderStock();}
    catch(error){if((error.name==='AbortError'&&!timedOut)||own!==newsGeneration||selected!==scope)return;stock=null;answerController?.abort();q('#stock-news-answer').textContent='';q('#selected-news-tag').textContent='News · unavailable';q('#selected-news-tag').className='selected-news-tag';q('#stock-news-result').innerHTML='<p class="desk-empty">News could not update. The chart remains usable. Retry when the source connection recovers.</p><button type="button" data-refresh-stock-news>Retry news</button>';briefPane.innerHTML='<p class="desk-empty">The stock briefing is unavailable. No sentiment is being claimed.</p>';}
    finally{clearTimeout(timeout);if(own===newsGeneration)newsBusy=false;}
  }
  news.addEventListener('click',event=>{if(event.target.closest('[data-refresh-stock-news]'))loadNews();const prompt=event.target.closest('[data-news-prompt]'),story=event.target.closest('[data-explain-story]');if((prompt||story)&&stock&&!newsBusy){q('#stock-news-question-input').value=story?'Explain story '+story.dataset.explainStory:prompt.dataset.newsPrompt;q('#stock-news-question').requestSubmit();}});
  news.addEventListener('click',event=>{
    const dial=event.target.closest('[data-dial]');if(!dial)return;
    openDial=openDial===dial.dataset.dial?null:dial.dataset.dial;
    for(const button of news.querySelectorAll('[data-dial]'))button.setAttribute('aria-expanded',String(button.dataset.dial===openDial));
    for(const kind of ['score','confidence']){const panel=q('#dial-how-'+kind);if(panel)panel.hidden=kind!==openDial;}
  });
  const readDot=event=>{const dot=event.target.closest('[data-readout]');if(dot)q('.timeline-readout').textContent=dot.dataset.readout;};
  news.addEventListener('focusin',readDot);news.addEventListener('pointerover',readDot);news.addEventListener('click',readDot);
  // One tab stop for the timeline; the arrow keys move between its dots.
  news.addEventListener('keydown',event=>{
    const dot=event.target.closest('.timeline-hit');if(!dot||!['ArrowLeft','ArrowRight','Home','End'].includes(event.key))return;
    event.preventDefault();const dots=[...news.querySelectorAll('.timeline-hit')],at=dots.indexOf(dot);
    const next=dots[event.key==='Home'?0:event.key==='End'?dots.length-1:Math.min(dots.length-1,Math.max(0,at+(event.key==='ArrowRight'?1:-1)))];
    for(const other of dots)other.tabIndex=other===next?0:-1;next.focus();
  });
  news.addEventListener('change',event=>{if(event.target.id==='reader-news-filter'){newsFilter=event.target.value;renderStock();q('#reader-news-filter').focus();}});
  q('#stock-news-question').addEventListener('submit',async event=>{
    event.preventDefault();const question=q('#stock-news-question-input').value.trim();if(!question||!stock||newsBusy)return;
    answerController?.abort();answerController=new AbortController();const id=stock.brief_id,scope=selected;q('#stock-news-answer').textContent='Reading the score and its sources…';
    const requestController=answerController;let timedOut=false;const timeout=setTimeout(()=>{timedOut=true;requestController.abort();},15000);
    try{const response=await fetch('/api/news/explain',{method:'POST',headers:{'Content-Type':'application/json'},signal:requestController.signal,body:JSON.stringify({brief_id:id,question})});if(!response.ok)throw Error('Refresh this stock’s news and try again.');const answer=await response.json();if(!v.answerIsCurrent({answer,requestedId:id,requestedSymbol:scope,selected,stock}))return;q('#stock-news-answer').innerHTML=R.answer(answer);q('#stock-news-question-input').value='';}
    catch(error){if(selected===scope&&stock?.brief_id===id&&(error.name!=='AbortError'||timedOut))q('#stock-news-answer').textContent=timedOut?'The explanation took too long. Try again.':error.message;}
    finally{clearTimeout(timeout);}
  });
  window.addEventListener('arthadesk:scope',event=>beginScope(event.detail.symbol));
  window.addEventListener('arthadesk:chart',event=>{
    const payload=event.detail,symbol=payload.analysis.symbol;if(symbol!==selected)return;
    const candles=payload.chart.candles,last=candles.at(-1);
    if(last){selectedChart={symbol,close:last.close,interval:payload.analysis.interval,as_of:payload.analysis.as_of,source_time:new Date(last.time*1000).toISOString()};renderIdentity();}
  });
  window.ArthaDesk={selectStock,showPane};showPane(location.hash==='#news'?'news':'technical');
  const oldShowPanel=window.PatternLensWorkspace.showPanel;window.PatternLensWorkspace.showPanel=name=>{showPane('technical');oldShowPanel(name);};
  async function initialize(){
    try{const response=await fetch('/api/market');if(!response.ok)throw Error();instruments=(await response.json()).instruments;v.setDirectoryCount(instruments.length);document.querySelectorAll('#news-coverage-line,[data-coverage-line]').forEach(node=>{node.textContent=v.coverageLine();});renderMarket();renderIdentity();refreshQuotes();loadWatch();}catch{q('#market-list').innerHTML='<p class="market-empty">The stock directory is unavailable. Use the chart Symbol field.</p>';}
    q('#stock-news-title').textContent=(instruments.find(s=>s.symbol===selected)?.name||selected)+' · news';loadNews();
  }
  window.addEventListener('hashchange',()=>{if(active()){if(!stock)loadNews();refreshQuotes();loadWatch();}});
  document.addEventListener('visibilitychange',()=>{if(document.hidden){newsController?.abort();answerController?.abort();}else if(active()){loadNews();refreshQuotes();loadWatch();}});
  setInterval(()=>{if(active()&&!newsBusy)loadNews();},120000);setInterval(refreshQuotes,30000);
  initialize();
})();
