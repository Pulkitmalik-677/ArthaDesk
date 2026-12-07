/* Pure pattern inspection over the engine's real OHLC evidence. No inference. */
(function(root,factory){const api=factory();if(typeof module==='object'&&module.exports)module.exports=api;else root.PatternLensPatternLab=api;})(typeof window==='undefined'?globalThis:window,function(){
  const escape=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const key=e=>e.formation_id||`${e.chart_time}:${e.canonical_pattern||e.pattern}`;
  const tone=e=>e.expected_direction>0?'bullish':e.expected_direction<0?'bearish':'neutral';
  function stage(event,last){
    if(event.bar_index===last)return {text:'Close unverified',kind:'forming'};
    if(event.source==='price_structure')return {text:({developing:'Developing',breakout_confirmed:'Breakout observed',invalidated:'Invalidated',expired:'Expired'})[event.signal_state]||'Structure',kind:event.signal_state};
    if(absTA(event)===200)return {text:'Setup confirmation observed',kind:'setup_confirmation'};
    const review=event.candle_review||{};
    if(review.confirmation_index!=null&&review.confirmation_index<=last-1){
      if(review.follow_through==='invalidated_on_close')return {text:'Later invalidated',kind:'invalidated'};
      if(['range_follow_through','close_confirmation'].includes(review.follow_through))return {text:'Follow-through observed',kind:'follow_through'};
    }
    return {text:review.follow_through==='awaiting_close'?'Awaiting follow-through':'Shape detected',kind:'shape'};
  }
  const absTA=e=>typeof e.ta_value==='number'?Math.abs(e.ta_value):0;
  function build(payload,lookback=20,kind='candles',direction='any'){
    const bars=payload?.chart?.candles||[],last=bars.length-1;
    const windowSize=[20,50,100].includes(Number(lookback))?Number(lookback):20;
    const start=Math.max(0,last-windowSize),unique=new Map();
    for(const event of payload?.analysis?.detected_signals||[]){
      const end=event.bar_index,structure=event.source==='price_structure';
      if(!Number.isInteger(end)||end<start||end>last||structure!==(kind==='structures'))continue;
      if(direction!=='any'&&tone(event)!==direction)continue;
      const first=event.geometry?.start_index??event.evidence_span?.start_index??end;
      if(!Number.isInteger(first)||first<0||first>end)continue;
      const item={event,id:key(event),start:first,end,forming:end===last,tone:tone(event),
        exact:!!event.geometry||event.evidence_span?.scope==='pattern_candles',
        name:event.display_name||event.canonical_pattern||event.pattern,state:stage(event,last)};
      const prior=unique.get(item.id);
      if(!prior||(event.shape_score||0)>(prior.event.shape_score||0))unique.set(item.id,item);
    }
    const items=[...unique.values()].sort((a,b)=>b.end-a.end||Number(b.exact)-Number(a.exact)||
      Number(b.event.candle_review?.context_compatible===true)-Number(a.event.candle_review?.context_compatible===true)||
      (b.end-b.start)-(a.end-a.start)||(b.event.shape_score||0)-(a.event.shape_score||0));
    const closed=items.filter(i=>!i.forming),forming=items.filter(i=>i.forming);
    return {items,closed,forming,start,last,windowSize,
      preferred:closed.find(i=>i.exact&&i.end>=(last-5)&&i.event.candle_review?.context_compatible===true&&i.end>i.start)||closed.find(i=>i.exact)||closed[0]||forming[0]||null,
      counts:{bullish:closed.filter(i=>i.tone==='bullish').length,bearish:closed.filter(i=>i.tone==='bearish').length,neutral:closed.filter(i=>i.tone==='neutral').length}};
  }
  function inspection(item,payload){
    const e=item.event,bars=payload.chart.candles,review=e.candle_review||{},at=payload.chart.inspection?.[item.end]||{};
    const fit=typeof e.shape_score==='number'?Math.round(e.shape_score*100):null;
    const context=review.prior_trend?.state||'unavailable';
    const direction=Number(e.expected_direction)||0;
    const agreement=direction&&at.st_direction?direction===at.st_direction:'unavailable';
    const macd=direction&&Number.isFinite(at.macd_histogram)?direction*at.macd_histogram>0:null;
    const start=bars[item.start],end=bars[item.end];
    const range=bars.slice(item.start,item.end+1),low=Math.min(...range.map(b=>b.low)),high=Math.max(...range.map(b=>b.high));
    const combination=e.source==='price_structure'?'Frozen swing geometry':item.exact?`${item.end-item.start+1}-candle combination`:'Detection candle only · setup unresolved';
    const name=String(item.name).toLowerCase();
    const shape=/harami/.test(name)?'The later real body sits inside the preceding real body. Earlier trend and subsequent closes decide how useful that compression is.':
      /engulf/.test(name)?'The later real body envelops the preceding real body. This describes body geometry, not a guaranteed reversal.':
      /hikkake/.test(name)?'An inside-bar setup is followed by a directional range displacement. The recognizer tracks any later qualifying confirmation separately.':
      /hammer|hanging man|shooting star/.test(name)?'Body and wick proportions indicate price rejection. The preceding trend distinguishes a reversal candidate from a similar-looking candle.':
      e.source==='ta_lib'?`The ${item.name} morphology rule matched the original OHLC bars. Context checks are separate; no learned visual confirmation is implied.`:
      e.rule_explanation?.shape||'The engine matched the original OHLC geometry.';
    return {fit,context,agreement,macd,low,high,start,end,combination,shape,
      checks:[
        {label:'Localization',value:combination,tone:item.exact?'pass':'uncertain'},
        ...(absTA(e)&&e.ta_setup_index!=null?[{label:'Recognizer stage',value:absTA(e)===200?'Setup + later confirmation localized':'Setup localized · later confirmation separate',tone:absTA(e)===200?'pass':'uncertain'}]:[]),
        {label:'Prior trend',value:context==='unavailable'?'Not enough prior bars':`${context} · ${review.context_compatible===true?'context fits':review.context_compatible===false?'shape only':'not directional'}`,tone:review.context_compatible===true?'pass':review.context_compatible===false?'conflict':'uncertain'},
        {label:'Location at pattern close',value:({near_support:'Near pre-existing support',near_resistance:'Near pre-existing resistance',no_nearby_zone:'No nearby pre-existing zone'})[review.location]||'No level corroboration available',tone:review.location?.startsWith('near_')?'pass':'uncertain'},
        {label:'Supertrend at detection',value:agreement==='unavailable'?'Not established / not directional':agreement?'Aligned with pattern direction':'Opposes pattern direction',tone:agreement==='unavailable'?'uncertain':agreement?'pass':'conflict'},
        {label:'MACD at detection',value:macd===null?'Unavailable / not directional':macd?'Histogram aligned':'Histogram opposes or is flat',tone:macd===null?'uncertain':macd?'pass':'conflict'},
      ],
      boundary:direction&&item.exact&&e.source!=='price_structure'?{
        follow:review.confirmation_price,invalid:review.invalidation_price,
        note:'Historical review boundaries, not entry orders or price targets.'}:null};
  }
  function miniature(item,bars,{width=280,height=100}={}){
    const from=Math.max(0,item.start-4,item.end-39),to=item.end;
    const data=bars.slice(from,to+1);
    if(!data.length||data.some(b=>![b.open,b.high,b.low,b.close].every(Number.isFinite)))return '';
    const low=Math.min(...data.map(b=>b.low)),high=Math.max(...data.map(b=>b.high)),range=Math.max(high-low,Math.abs(high)*.001,1e-6);
    const step=(width-20)/data.length,y=p=>8+(high-p)/range*(height-30),bodyWidth=Math.max(1,Math.min(14,step*.6));
    let svg=`<svg viewBox="0 0 ${width} ${height}" role="img" aria-label="${escape(item.name)}: actual source candles, selected combination highlighted"><line x1="8" y1="${height-20}" x2="${width-8}" y2="${height-20}" stroke="#253345"/>`;
    for(let n=0;n<data.length;n++){
      const b=data[n],i=from+n,x=10+step*(n+.5),selected=i>=item.start,color=b.close>=b.open?'#55c9a7':'#ef726b';
      if(selected)svg+=`<rect x="${x-step*.48}" y="4" width="${step*.96}" height="${height-22}" rx="2" fill="${item.tone==='bullish'?'#55c9a7':item.tone==='bearish'?'#ef726b':'#d9b768'}" opacity=".08"/>`;
      svg+=`<g opacity="${selected?1:.35}"><line x1="${x}" y1="${y(b.high)}" x2="${x}" y2="${y(b.low)}" stroke="${color}" stroke-width="1.3"/><rect x="${x-bodyWidth/2}" y="${Math.min(y(b.open),y(b.close))}" width="${bodyWidth}" height="${Math.max(1,Math.abs(y(b.open)-y(b.close)))}" fill="${color}"/></g>`;
      if(selected&&data.length<=14)svg+=`<text x="${x}" y="${height-3}" fill="#91b6be" font-size="8" text-anchor="middle">${i-item.start+1}</text>`;
    }
    return svg+'</svg>';
  }
  function resolveSelection(view,previous){return view.items.find(item=>item.id===previous)||view.preferred||null;}
  return {build,inspection,miniature,key,tone,escape,stage,resolveSelection};
});
