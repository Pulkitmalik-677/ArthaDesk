/* Watchlist: a list kept in this browser only, the tone last seen for each entry, and escaped overview markup. */
(function(root,factory){
  const view=typeof module==='object'?require('./news-view.js'):root.ArthaNewsView;
  const api=factory(view);if(typeof module==='object')module.exports=api;else root.ArthaWatchlist=api;
})(typeof globalThis!=='undefined'?globalThis:this,function(v){
  const e=v.escape;
  const KEY='arthadesk.watchlist.v1',LIMIT=20,MAX_CHARS=8000;
  const SYMBOL=/^(\^NSEI|\^NSEBANK|[A-Z0-9&-]{1,29}\.NS)$/;
  const BAND={bullish:'Bullish',neutral:'Neutral',bearish:'Bearish'};
  const known=band=>Object.prototype.hasOwnProperty.call(BAND,band)?band:null;

  // Anything unreadable, oversized or unexpected is ignored, entry by entry where possible.
  function parse(text){
    if(typeof text!=='string'||text.length>MAX_CHARS)return [];
    let data;try{data=JSON.parse(text);}catch{return [];}
    if(!data||data.version!==1||!Array.isArray(data.items))return [];
    const items=[],used=new Set();
    for(const raw of data.items){
      if(items.length===LIMIT)break;
      if(!raw||typeof raw.symbol!=='string'||!SYMBOL.test(raw.symbol)||used.has(raw.symbol))continue;
      used.add(raw.symbol);
      const seen=known(raw.seen),dated=typeof raw.changed_at==='string'&&raw.changed_at.length<40&&!Number.isNaN(Date.parse(raw.changed_at));
      const to=seen&&dated&&known(raw.to)!==seen?known(raw.to):null;
      items.push({symbol:raw.symbol,seen,to,changed_at:to?raw.changed_at:null});
    }
    return items;
  }
  // `storage` returns the browser store and may throw; the list then lives in memory for this page.
  function createStore(storage){
    let items=[],persistent=true;
    try{items=parse(storage().getItem(KEY));}catch{persistent=false;}
    const save=()=>{try{storage().setItem(KEY,JSON.stringify({version:1,items}));persistent=true;}catch{persistent=false;}};
    const find=symbol=>items.find(item=>item.symbol===symbol);
    return {
      get persistent(){return persistent;},
      list:()=>items.map(item=>({...item})),
      symbols:()=>items.map(item=>item.symbol),
      has:symbol=>Boolean(find(symbol)),
      add(symbol){
        if(typeof symbol!=='string'||!SYMBOL.test(symbol))return 'invalid';
        if(find(symbol))return 'exists';
        if(items.length>=LIMIT)return 'full';
        items.push({symbol,seen:null,to:null,changed_at:null});save();return 'added';
      },
      remove(symbol){items=items.filter(item=>item.symbol!==symbol);save();},
      // A finished reading with a band is compared with the band last seen. "No reading" changes nothing.
      observe(rows,now){
        let changed=false;
        for(const row of rows||[]){
          const item=find(row.symbol),band=known(row.band);
          if(!item||!band||row.scoring)continue;
          if(!item.seen){item.seen=band;changed=true;}
          else if(band===item.seen){if(item.to){item.to=null;item.changed_at=null;changed=true;}}
          else if(band!==item.to){item.to=band;item.changed_at=now;changed=true;}
        }
        if(changed)save();
      },
      markSeen(symbol){const item=find(symbol);if(!item||!item.to)return;item.seen=item.to;item.to=null;item.changed_at=null;save();},
    };
  }
  const flag=item=>item&&item.to?{from:BAND[item.seen],to:BAND[item.to],at:item.changed_at}:null;

  const signed=n=>{const x=Math.round(n*10)/10+0;return (x>0?'+':'')+x.toFixed(1);};
  const money=(n,symbol)=>(symbol.startsWith('^')?'':'₹')+new Intl.NumberFormat('en-IN',{maximumFractionDigits:2,minimumFractionDigits:2}).format(n)+(symbol.startsWith('^')?' pts':'');
  const day=value=>{const d=new Date(value+'T00:00:00Z');return Number.isNaN(d.valueOf())?'':new Intl.DateTimeFormat('en-IN',{timeZone:'UTC',day:'2-digit',month:'short',year:'numeric'}).format(d);};
  const barX=score=>Math.round((Math.max(-1,Math.min(1,score))*100+100)*10)/10;
  // The words of one row, shared by the overview and its plain table.
  function words(row,item){
    const why=row.reasons||{},change=flag(item),pattern=row.latest_pattern;
    return {
      price:Number.isFinite(row.price)?money(row.price,row.symbol):'No price',
      change:Number.isFinite(row.change_percent)?(row.change_percent>0?'+':'')+row.change_percent.toFixed(1)+'%':'—', // as in Markets
      priceNote:row.price_date?'Saved daily bar of '+day(row.price_date):why.price||'',
      band:row.band&&Number.isFinite(row.score)?BAND[row.band]:'No reading',
      score:row.band&&Number.isFinite(row.score)?signed(row.score*100):'—',
      toneNote:why.news||(row.scoring?'Still being scored; this can change':''),
      confidence:Number.isFinite(row.confidence)?(row.confidence*100).toFixed(1)+'%':'—',
      confidenceNote:Number.isFinite(row.confidence)?'':why.confidence||why.news||'',
      counted:Number.isFinite(row.counted_stories)?String(row.counted_stories):'—',
      pattern:pattern?pattern.name:'None',
      patternNote:pattern?day(pattern.date)+(pattern.on_latest_bar?' · latest bar, may still change':''):why.pattern||'',
      flag:change?`Tone changed: ${change.from} to ${change.to} · ${v.time(change.at)}`:'',
    };
  }
  function bar(row,text){
    const reading=Boolean(row.band)&&Number.isFinite(row.score);
    const label=reading?`${row.name} news tone ${text.band}, score ${text.score} on a scale from -100 to +100; Neutral is between -15 and +15.`:`${row.name} news tone: No reading. ${text.toneNote}`.trim();
    const marker=reading?`<line class="wl-marker" data-x="${barX(row.score)}" x1="${barX(row.score)}" x2="${barX(row.score)}" y1="0" y2="14"/>`:'';
    return `<svg class="wl-bar${reading?'':' is-muted'}" viewBox="0 0 200 14" preserveAspectRatio="none" role="img" aria-label="${e(label)}" focusable="false"><rect class="wl-negative" x="0" y="3" width="85" height="8"/><rect class="wl-neutral" x="85" y="3" width="30" height="8"/><rect class="wl-positive" x="115" y="3" width="85" height="8"/>${marker}</svg>`;
  }
  const cell=(label,main,note,extra='')=>`<div class="wl-cell"><span class="wl-label">${e(label)}</span><strong>${e(main)}</strong>${extra}${note?`<small>${e(note)}</small>`:''}</div>`;
  function overviewRow(row,item){
    const t=words(row,item),tone=row.change_percent>0?'bullish':row.change_percent<0?'bearish':'';
    return `<li class="wl-row" data-wl-row="${e(row.symbol)}"><div class="wl-cell wl-name"><button type="button" class="wl-open" data-wl-open="${e(row.symbol)}" data-focus-key="open-${e(row.symbol)}">${e(row.name)}</button><small>${e(row.symbol.replace('.NS',''))}</small></div>${cell('Price · day change',t.price,t.priceNote,`<span class="wl-change ${tone}">${e(t.change)}</span>`)}${cell('News tone',t.band+(t.score==='—'?'':' '+t.score),t.toneNote,bar(row,t))}${cell('EAF-HAT confidence',t.confidence,t.confidenceNote)}${cell('Latest candle pattern',t.pattern,t.patternNote)}<button type="button" class="star is-on" data-star="${e(row.symbol)}" data-focus-key="star-${e(row.symbol)}" aria-pressed="true" aria-label="Remove ${e(row.name)} from watchlist">★</button>${t.flag?`<p class="wl-flag"><span>${e(t.flag)}</span><button type="button" data-wl-seen="${e(row.symbol)}" data-focus-key="seen-${e(row.symbol)}" aria-label="Mark ${e(row.name)} tone change as seen">Mark as seen</button></p>`:''}</li>`;
  }
  const HEADINGS=['Instrument','Price','Day change','News tone','Score','Confidence','Stories counted','Latest candle pattern','Tone change'];
  function table(rows,items,open){
    const body=rows.map(row=>{const t=words(row,items.get(row.symbol));
      const cells=[row.name,t.price,t.change,t.band,t.score,Number.isFinite(row.confidence)?t.confidence:t.confidenceNote||'—',t.counted,row.latest_pattern?`${t.pattern}, ${t.patternNote}`:t.patternNote||t.pattern,t.flag||'—'];
      return `<tr>${cells.map((value,i)=>`<td data-label="${e(HEADINGS[i])}">${e(value)}</td>`).join('')}</tr>`;}).join('');
    return `<details class="wl-table" id="wl-table"${open?' open':''}><summary data-focus-key="wl-table">Show as table</summary><table><caption class="sr-only">Watchlist overview</caption><thead><tr>${HEADINGS.map(h=>`<th scope="col">${e(h)}</th>`).join('')}</tr></thead><tbody>${body}</tbody></table></details>`;
  }
  const PATTERNS='<svg class="chart-defs" width="0" height="0" aria-hidden="true" focusable="false"><defs><pattern id="wl-negative" patternUnits="userSpaceOnUse" width="5" height="5" patternTransform="rotate(45)"><rect width="5" height="5" fill="#b4574f"/><rect width="2" height="5" fill="#e9a39b"/></pattern><pattern id="wl-neutral" patternUnits="userSpaceOnUse" width="5" height="5"><rect width="5" height="5" fill="#5c7080"/><circle cx="2.5" cy="2.5" r="1.2" fill="#b9c9d4"/></pattern></defs></svg>';
  const NOTE='From saved daily bars and stored stories. Tone is not a price forecast, and confidence is EAF-HAT’s own output probability, not a measured accuracy. The list is kept in this browser only. There are no accounts, portfolio import, e-mail or push alerts.';
  // phase: 'loading' before the first answer, 'error' when an update failed, otherwise 'ready'.
  function overview({items,summary,phase,persistent=true,tableOpen=false}){
    const head=`<div class="wl-head"><h2 id="watchlist-title">Watchlist</h2><span>${items.length} of ${LIMIT}</span></div>`;
    const memory=persistent?'':'<p class="wl-note" role="status">This browser is blocking storage, so the list lasts only until the page is closed.</p>';
    if(!items.length)return `${head}${memory}<div class="wl-empty" data-wl-state="empty"><p><strong>Star a stock to follow it here</strong></p><p>Use ☆ next to a stock in Markets or in the stock header. Up to ${LIMIT} instruments.</p></div><p class="wl-note">${e(NOTE)}</p>`;
    const byItem=new Map(items.map(item=>[item.symbol,item]));
    const rows=(summary?.rows||[]).filter(row=>byItem.has(row.symbol));
    const failed=phase==='error'?'<p class="wl-note" role="status">The watchlist could not update. Your list is kept. <button type="button" data-wl-retry data-focus-key="wl-retry">Retry</button></p>':'';
    if(!rows.length)return `${head}${memory}${failed||'<p class="desk-loading" data-wl-state="loading" role="status">Reading saved prices and stories…</p>'}`;
    const model=summary.model?.state;
    const notice=model==='not_available'||model==='error'?'<p class="desk-notice" role="status">Model not available. No sentiment is shown and no other model is used.</p>':model==='loading'?'<p class="desk-notice" role="status">EAF-HAT is loading. Readings appear when it is ready.</p>':'';
    const waiting=items.length-rows.length;
    return `${head}${memory}${failed}${notice}${PATTERNS}<div class="wl-columns" aria-hidden="true"><span>Instrument</span><span>Price · day change</span><span>News tone, −100 to +100</span><span>EAF-HAT confidence</span><span>Latest candle pattern</span></div><ul class="wl-rows" data-wl-state="loaded">${rows.map(row=>overviewRow(row,byItem.get(row.symbol))).join('')}</ul>${waiting>0?`<p class="wl-note" role="status">Reading ${waiting} more…</p>`:''}${table(rows,byItem,tableOpen)}<p class="wl-note">Updated ${e(v.time(summary.as_of_utc))}. ${e(NOTE)}</p>`;
  }
  return {KEY,LIMIT,parse,createStore,flag,overview,barX,NOTE};
});
