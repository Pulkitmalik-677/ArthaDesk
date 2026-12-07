/* Investor briefing. Content remains data: escaped text, HTTPS citations, no tools. */
(() => {
  const q=s=>document.querySelector(s),v=ArthaNewsView,e=v.escape;
  let brief=null,busy=false,controller=null,generation=0,visible=15,answerController=null,submittedQuery='ALL';
  const active=()=>!location.hash||location.hash==='#news';
  function link(url,label){const safe=v.safeLink(url);return safe?`<a href="${e(safe)}" target="_blank" rel="noopener noreferrer">${e(label)}</a>`:e(label);}
  function sources(){
    q('#news-sources').innerHTML=brief.sources.map(s=>`<article class="source-connection"><strong>${e(s.name)}</strong><span class="connection-state">${e(({retrieved:'Feed retrieved',not_modified:'Feed unchanged',unavailable:'Unavailable · saved items only',empty_feed:'Feed has no usable items',not_fetched:'Not checked yet',permission_required:'Permission required',licensed_connector_required:'Licensed access required',credentials_and_explicit_opt_in_required:'Not connected · API access needed'})[s.status]||s.status)}</span><p>${e(s.reason||'Registered feed; individual claims not independently verified.')}</p>${s.last_success_at_utc?`<p>Last retrieval ${e(v.time(s.last_success_at_utc))}</p>`:''}${link(s.url,'Source / access information ↗')}</article>`).join('');
    q('#news-sources').querySelectorAll('.source-connection').forEach((card,index)=>{
      const source=brief.sources[index],f=source.content_freshness;
      if(source.status==='offline_saved_only')card.querySelector('.connection-state').textContent='Offline · saved metadata only';
      if(!f||!source.enabled&&source.status!=='offline_saved_only')return;
      const p=document.createElement('p');
      p.textContent=f.status==='recent_dated_items'?`${f.recent_dated_items} dated items within 7 days · latest ${v.time(f.latest_publication_at_utc)}`:
        f.status==='undated_items_only'?`${f.undated_items} undated items · publication freshness unknown; excluded from aggregated tone.`:
        f.status==='stale_dated_items'?`Stale dated feed · latest ${v.time(f.latest_publication_at_utc)}. Excluded from recent analysis.`:'No stored dated coverage to assess.';
      if(f.status==='stale_dated_items')p.style.color='#e5b276';card.append(p);
    });
  }
  function renderStories(){
    if(!brief)return;
    const items=v.filter(brief.articles,q('#news-source').value,q('#news-tone').value);
    q('#news-list-count').textContent=`${items.length} in loaded view`;
    q('#news-stories').innerHTML=items.length?items.slice(0,visible).map(a=>`<article class="news-story"><div class="story-meta"><strong>${e(a.source_name)}</strong><span>· ${e(v.time(a.published_at_utc))}</span><span class="source-kind">${a.source_kind==='official_release'?'Official release':a.source_kind==='social_post'?'Curated social post · claims unverified':'Publisher feed'}</span>${a.source_status==='unavailable'?'<span class="saved-only">Saved item · source unavailable</span>':''}</div><h3>${link(a.url,a.title)}</h3><div class="story-entities">${a.entities.length?a.entities.map(entity=>`<button type="button" class="entity-news ${v.tone(entity.sentiment.label)}" data-news-symbol="${e(entity.symbol)}">${e(entity.name)} · ${e(v.tone(entity.sentiment.label))}</button>`).join(''):'<span class="muted">Market context · no supported issuer linked</span>'}</div><details><summary>Evidence & provenance</summary><p>First seen ${e(v.time(a.first_seen_at_utc))}. Publication: ${e(a.timestamp_kind)}. Claim verification: not independently verified.</p>${a.entities.map(entity=>`<p>${e(entity.name)} · ${e(entity.sentiment.method)} · uncalibrated sentiment, not price probability</p>${entity.sentiment.evidence?`<blockquote>${e(entity.sentiment.evidence)}</blockquote>`:''}`).join('')}<p>Content version ${e(a.content_sha256.slice(0,12))}. Identical normalized headlines are grouped for tone aggregation, not treated as corroboration.</p></details></article>`).join(''):'<div class="news-empty">No matching coverage in the currently retrieved feeds. This does not mean no news exists. Try all market news or inspect source availability below.</div>';
    q('#news-stories').querySelectorAll('article.news-story').forEach((card,index)=>{
      for(const entity of items[index].entities){
        const s=entity.sentiment;
        if(s.class_scores){const p=document.createElement('p');p.textContent=`${entity.name} · class scores: `+Object.entries(s.class_scores).map(([label,value])=>`${label} ${(value*100).toFixed(1)}/100`).join(' · ')+'. Uncalibrated sentiment, not factual confidence or price probability.';card.querySelector('details').append(p);}
        if(s.text_cues?.length){const p=document.createElement('p');p.className='news-text-cues';p.textContent=`ML word cues for ${s.cue_class}: `+s.text_cues.map(c=>`${c.term} (${c.contribution>0?'+':''}${c.contribution.toFixed(3)})`).join(' · ')+'. Signed logit contributions; character cues and other terms also contribute. Not causation or transformer attention.';card.querySelector('details').append(p);}
      }
    });
    q('#news-more').hidden=items.length<=visible;
  }
  function render(){
    const c=brief.coverage;
    q('.live-dot').style.background=c.source_feeds_available?'#66c7ad':'#d6b97b';
    q('#news-connection').textContent=`Checked ${v.time(brief.as_of_utc)} · feeds checked every 2 min`;
    q('#news-notice').textContent=`${brief.symbol==='ALL'?'Market-wide briefing':brief.symbol+' · directly linked mentions only'} · ${c.source_feeds_available} feed connections available. Source identity is screened; claims are not fact-checked. No technical/news forecast is combined.${brief.refresh.status==='refresh_in_progress'?' Feed refresh is still running; this view uses currently stored items.':''}`;
    if(brief.query_coverage&&!brief.query_coverage.supported)q('#news-notice').textContent=brief.query_coverage.message+' '+q('#news-notice').textContent;
    if(brief.refresh.status==='offline_saved_only')q('#news-notice').textContent='Offline preview: saved news metadata only. '+q('#news-notice').textContent;
    q('#news-notice').textContent+=` ${c.source_feeds_with_recent_dated_items} feeds contain dated items within 7 days; other feeds may be undated or stale.`;
    q('#news-symbols').innerHTML=(brief.supported_symbols||[]).map(s=>`<option value="${e(s.name)}">${e(s.symbol)}</option>`).join('');
    q('#news-metrics').innerHTML=[['Matching headlines',c.matching_articles,'Recent or publication-unknown'],['Headline groups',c.unique_headline_clusters,'Exact normalized deduplication'],['Dated-news feeds',c.source_feeds_with_recent_dated_items,'Items within 7 days · not truth votes'],['Linked issuers',brief.watch.length,`${c.entity_aliases} curated symbols supported`]].map(([label,n,note])=>`<article class="news-metric"><span>${e(label)}</span><strong>${e(n)}</strong><small>${e(note)}</small></article>`).join('');
    q('#news-digest').innerHTML=brief.briefing.citations.length?brief.briefing.citations.map(a=>`<li>${link(a.url,a.title)}<small>${e(a.source)} · ${e(v.time(a.published_at_utc))}</small></li>`).join(''):'<li>No source-backed digest is available yet. Check connection status below.</li>';
    const selected=q('#news-source').value;
    q('#news-source').innerHTML='<option value="all">All connected sources</option>'+brief.sources.filter(s=>s.enabled).map(s=>`<option value="${e(s.id)}">${e(s.name)}</option>`).join('');
    q('#news-source').value=[...q('#news-source').options].some(o=>o.value===selected)?selected:'all';
    q('#news-watch').innerHTML=brief.watch.length?brief.watch.slice(0,8).map(a=>`<div class="news-watch-row"><div><button type="button" data-news-symbol="${e(a.symbol)}">${e(a.name)}</button><small>${a.headlines} headline groups · ${a.source_count} feeds</small></div><span class="tone-count">${a.positive} positive · ${a.negative} negative<br>${a.neutral} neutral · ${a.uncertain} uncertain</span><button type="button" class="open-chart" data-news-chart="${e(a.symbol)}">Inspect price action ↗</button></div>`).join(''):'<p class="muted">No supported issuer mentions available. General headlines remain unscored at stock level.</p>';
    q('#news-model-name').textContent=brief.model.trained_model_available?'EAF-HAT · active':brief.model.state==='loading'?'EAF-HAT is loading':'Sentiment unavailable';
    q('#news-model-note').textContent=brief.model.trained_model_available?'Our entity-aware EAF-HAT model scores each linked company. Dataset evaluation is not live accuracy; scores are not calibrated price probabilities.':brief.model.state==='loading'?'EAF-HAT is loading. No sentiment is shown until it is ready.':'Model not available. Headlines remain accessible and no sentiment is shown.';
    sources();renderStories();
  }
  async function load(){
    if(!active()||document.hidden)return;
    controller?.abort();controller=new AbortController();const own=++generation;busy=true;
    q('#news-refresh').disabled=true;q('#news-connection').textContent='Reading source evidence…';
    const symbol=submittedQuery;
    try{
      const response=await fetch(`/api/news?symbol=${encodeURIComponent(symbol)}`,{signal:controller.signal});
      if(!response.ok){const error=await response.json();throw new Error(error.detail||'News unavailable');}
      const payload=await response.json();if(own!==generation)return;
      if(brief&&brief.brief_id!==payload.brief_id){answerController?.abort();q('#news-answer').textContent='The briefing changed. Ask again against the current sources.';}
      brief=payload;render();
    }catch(error){if(error.name==='AbortError')return;q('#news-connection').textContent='News update unavailable';q('#news-notice').textContent=`${error.message}. ${brief?'Previous stories remain visible as saved evidence.':'No live news is being claimed.'} Technical charts remain separate.`;}
    finally{if(own===generation){busy=false;q('#news-refresh').disabled=false;}}
  }
  async function ask(question){
    if(!brief||busy)return;
    answerController?.abort();answerController=new AbortController();const own=brief.brief_id;
    q('#news-answer').textContent='Reading this briefing’s sources…';
    try{
      const response=await fetch('/api/news/explain',{method:'POST',headers:{'Content-Type':'application/json'},signal:answerController.signal,
        body:JSON.stringify({brief_id:own,question})});
      if(!response.ok)throw new Error('Briefing expired or unavailable. Refresh and try again.');
      const answer=await response.json();if(brief?.brief_id!==own)return;
      q('#news-answer').innerHTML=`<p>${e(answer.answer)}</p><small>Source-grounded digest · ${e(v.time(answer.as_of_utc))}</small>${answer.citations.map(a=>link(a.url,a.source+' · '+a.title)).join('')}`;
    }catch(error){if(error.name!=='AbortError')q('#news-answer').textContent=error.message;}
  }
  q('#news-filter').addEventListener('submit',event=>{event.preventDefault();submittedQuery=q('#news-symbol').value.trim()||'ALL';visible=15;load();});
  q('#news-refresh').addEventListener('click',load);
  q('#news-source').addEventListener('change',()=>{visible=15;renderStories();});
  q('#news-tone').addEventListener('change',()=>{visible=15;renderStories();});
  q('#news-more').addEventListener('click',()=>{visible+=15;renderStories();});
  q('#news-hub').addEventListener('click',event=>{
    const b=event.target.closest('button');if(!b)return;
    if(b.dataset.newsSymbol){q('#news-symbol').value=b.dataset.newsSymbol;submittedQuery=b.dataset.newsSymbol;visible=15;load();}
    if(b.dataset.newsChart){q('#symbol').value=b.dataset.newsChart;q('#interval').value='1d';populatePeriods();q('#period').value='2y';location.hash='workspace';if(!state.busy)runAnalysis();}
    if(b.dataset.newsQuestion)ask(b.dataset.newsQuestion);
  });
  q('#news-question-form').addEventListener('submit',event=>{event.preventDefault();const text=q('#news-question').value.trim();if(text){ask(text);q('#news-question').value='';}});
  window.addEventListener('hashchange',()=>{if(active())load();else{controller?.abort();answerController?.abort();}});
  document.addEventListener('visibilitychange',()=>{if(document.hidden){controller?.abort();answerController?.abort();}else if(active())load();});
  setInterval(()=>{if(!busy)load();},30000);
  load();
})();
