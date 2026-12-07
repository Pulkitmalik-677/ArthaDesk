/* News sentiment dials and charts: small drawing maths and escaped SVG strings, from stored numbers only. */
(function(root,factory){
  const view=typeof module==='object'?require('./news-view.js'):root.ArthaNewsView;
  const api=factory(view);if(typeof module==='object')module.exports=api;else root.ArthaNewsCharts=api;
})(typeof globalThis!=='undefined'?globalThis:this,function(v){
  const e=v.escape;
  const MIN_PAIRS=3,BAND=15,CX=100,CY=96,R=76,HALF_LIFE_HOURS=12;
  const clamp=(x,low,high)=>Math.min(high,Math.max(low,x));
  const round=x=>Math.round(x*100)/100+0;
  // Angles are measured in degrees from the left end of a half circle.
  const dialAngle=score=>180*(clamp(score,-100,100)+100)/200;
  const shareAngle=share=>180*clamp(share,0,1);
  const point=(cx,cy,r,angle)=>{const a=angle*Math.PI/180;return [round(cx-r*Math.cos(a)),round(cy-r*Math.sin(a))];};
  function arc(cx,cy,r,from,to){const [x1,y1]=point(cx,cy,r,from),[x2,y2]=point(cx,cy,r,to);return `M ${x1} ${y1} A ${r} ${r} 0 0 1 ${x2} ${y2}`;}
  const band=score=>score>BAND?'positive':score<-BAND?'negative':'neutral';
  const BAND_NAME={positive:'Positive',neutral:'Neutral',negative:'Negative'};
  const signed=n=>{const x=Math.round(n*10)/10+0;return (x>0?'+':'')+x.toFixed(1);};
  const percent=share=>(share*100).toFixed(1)+'%';
  const plural=(n,one,many)=>`${n} ${n===1?one:many}`;
  const counted=stock=>stock.stories.filter(a=>a.weight>0).sort((a,b)=>b.weight-a.weight);
  const peak=scores=>Math.max(scores.negative,scores.neutral,scores.positive);

  function paneState(stock){
    const model=stock.model||{},o=stock.overall,work=v.scoringWork(model,stock.stories);
    const name=model.state==='not_available'||model.state==='error'?'unavailable':model.state==='loading'?'loading':
      work.waiting?'scoring':!o.scored_stories?(o.stories?'no_label':'no_stories'):o.scored_stories<MIN_PAIRS?'few':'ready';
    return {name,work};
  }
  function link(url,label){const safe=v.safeLink(url);return safe?`<a href="${e(safe)}" target="_blank" rel="noopener noreferrer">${e(label)} ↗</a>`:e(label);}
  function table(id,caption,head,rows){
    return `<details class="chart-table" id="${e(id)}"><summary>Show as table</summary><table><caption class="sr-only">${e(caption)}</caption><thead><tr>${head.map(h=>`<th scope="col">${e(h)}</th>`).join('')}</tr></thead><tbody>${rows.map(r=>`<tr>${r.map(c=>`<td>${e(c)}</td>`).join('')}</tr>`).join('')}</tbody></table></details>`;
  }

  // ---- dials ------------------------------------------------------------------------------------
  const svg=(box,label,body,cls)=>`<svg class="${cls}" viewBox="${box}" role="img" aria-label="${e(label)}" focusable="false">${body}</svg>`;
  const text=(x,y,value,cls,anchor='middle')=>`<text x="${x}" y="${y}" class="${cls}" text-anchor="${anchor}">${e(value)}</text>`;
  function scoreDial(stock){
    const state=paneState(stock),score=stock.overall.score,hidden=state.name==='unavailable'||state.name==='loading';
    const value=hidden||score==null?null:score*100;
    const main=state.name==='unavailable'?'Model not available':state.name==='loading'?'Loading model':value!=null?signed(value):state.name==='scoring'?'Scoring':'No score';
    const under=value!=null?BAND_NAME[band(value)]:state.name==='no_label'?'No story has a clear label':state.name==='no_stories'?'No recent stories':'';
    const label=value!=null?`Sentiment score ${signed(value)} on a scale from -100 to +100, ${BAND_NAME[band(value)]} band, from ${plural(stock.overall.scored_stories,'counted story','counted stories')}.${state.name==='scoring'?' Scoring is still in progress.':''}`:`Sentiment score: ${main}. ${under}`.trim();
    const parts=[['negative',0,dialAngle(-BAND),'NEG'],['neutral',dialAngle(-BAND),dialAngle(BAND),'NEU'],['positive',dialAngle(BAND),180,'POS']];
    let body=parts.map(([name,from,to,short])=>{const [x,y]=point(CX,CY,R,(from+to)/2);return `<path class="dial-arc arc-${name}" d="${arc(CX,CY,R,from,to)}"/>`+text(x,y+3,short,'arc-label');}).join('');
    if(value!=null){const [x1,y1]=point(CX,CY,50,dialAngle(value)),[x2,y2]=point(CX,CY,88,dialAngle(value));body+=`<line class="dial-needle" data-angle="${round(dialAngle(value))}" x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}"/>`;}
    body+=text(CX,CY-6,main,value!=null?'dial-number':'dial-message')+text(CX,CY+12,under,'dial-under')+text(24,CY+16,'−100','dial-end')+text(176,CY+16,'+100','dial-end');
    return {state,value,main,under,html:svg('0 0 200 118',label,body,'dial-svg'+(value==null?' is-muted':''))};
  }
  function confidenceDial(stock){
    const state=paneState(stock),c=stock.overall.confidence||{value:null,counted_pairs:0},work=state.work;
    const value=state.name==='ready'?c.value:null;
    let main='No value',under='';
    if(state.name==='unavailable')main='Model not available';
    else if(state.name==='loading')main='Loading model';
    else if(state.name==='scoring'){main='Scoring';under=`${plural(work.waiting,'story','stories')} here still to score`;}
    else if(c.counted_pairs<MIN_PAIRS){main='Too few stories';under=`${c.counted_pairs} counted, ${MIN_PAIRS} needed`;}
    else if(value!=null){main=percent(value);under=plural(c.counted_pairs,'story counted','stories counted');}
    const label=value!=null?`EAF-HAT confidence ${percent(value)} on a scale from 0% to 100%, from ${plural(c.counted_pairs,'counted story','counted stories')}.`:`EAF-HAT confidence: ${main}. ${under}`.trim();
    const [t1x,t1y]=point(CX,CY,R+10,90),[t2x,t2y]=point(CX,CY,R+16,90);
    let body=`<path class="dial-arc arc-track" d="${arc(CX,CY,R,0,180)}"/>`;
    if(value!=null)body+=`<path class="dial-arc arc-fill" data-angle="${round(shareAngle(value))}" d="${arc(CX,CY,R,0,shareAngle(value))}"/>`;
    body+=`<line class="dial-tick" x1="${t1x}" y1="${t1y}" x2="${t2x}" y2="${t2y}"/>`+text(t2x+14,t2y+7,'50%','dial-end')+text(CX,CY-6,main,value!=null?'dial-number':'dial-message')+text(CX,CY+12,under,'dial-under')+text(24,CY+16,'0%','dial-end')+text(176,CY+16,'100%','dial-end');
    return {state,value,main,under,html:svg('0 0 200 118',label,body,'dial-svg'+(value==null?' is-muted':''))};
  }
  // Under three counted stories the window already holds the whole week, so say what that week had.
  function looked(stock,state){
    if(!['few','no_label','no_stories'].includes(state.name))return '';
    const total=stock.overall.stories,counted=stock.overall.scored_stories;
    if(!total)return 'Looked back 7 days: no saved feed story names this company.';
    const left=(stock.left_out||[]).filter(r=>r.reason!=='older than the time window used').map(r=>`${r.reason} (${r.count})`).join(', ');
    return `Looked back 7 days: ${plural(total,'story names','stories name')} this company and ${counted} ${counted===1?'is':'are'} counted.${left?` Left out: ${left}.`:''}`;
  }
  const CAPTION='How sure EAF-HAT is about the story labels counted here (its own output probability). It is not a measured accuracy and not a forecast.';
  function dialCard(kind,heading,dial,open,extra,rows){
    return `<div class="dial-card" data-dial-state="${e(dial.state.name)}"><h3>${e(heading)}</h3><button type="button" class="dial" data-dial="${kind}" data-focus-key="dial-${kind}" aria-expanded="${open===kind}" aria-controls="dial-how-${kind}">${dial.html}<span class="dial-hint">How this number is made</span></button>${extra}${table('dial-table-'+kind,heading,['Item','Value'],rows)}</div>`;
  }
  function how(stock,kind,open){
    const rows=counted(stock),confidence=kind==='confidence';
    const formula=confidence?'For each counted story, take the largest of its three class scores. The dial shows the weighted average of those, using the same weights as the sentiment score. With fewer than 3 counted stories no number is shown.':`Each counted story has a tone: its positive class score minus its negative class score, shown from −100 to +100. A newer story weighs more: weight halves every ${HALF_LIFE_HOURS} hours, and the weights add to 100%. The score is the sum of weight × tone. Above +15 is Positive, below −15 is Negative.`;
    const items=rows.map(a=>{const c=a.stock_sentiment.class_scores;return `<li>${link(a.url,a.title)}<span>${e(a.source_name)} · ${e(v.time(a.published_at_utc))}</span><span>Weight ${percent(a.weight)}${c?` · negative ${percent(c.negative)} · neutral ${percent(c.neutral)} · positive ${percent(c.positive)}`:''}</span><span>${confidence?(c?`Largest class score ${percent(peak(c))}`:''):`Tone ${signed(a.stock_sentiment.score*100)} · adds ${signed(a.contribution*100)}`}</span></li>`;}).join('');
    const dial=confidence?confidenceDial(stock):scoreDial(stock);
    const total=!rows.length?'No story is counted.':dial.value==null?`${plural(rows.length,'story','stories')} counted. No number is shown now.`:confidence?`Weighted average of the largest class score: ${percent(dial.value)}`:`Sum of weight × tone: ${signed(dial.value)}`;
    const left=stock.left_out||[],leftTotal=left.reduce((sum,row)=>sum+row.count,0);
    return `<section class="dial-how" id="dial-how-${kind}" aria-label="How this number is made" ${open===kind?'':'hidden'}><h4>How this number is made · ${confidence?'confidence':'score'}</h4><p>${e(formula)}</p>${items?`<ol>${items}</ol>`:''}<p class="how-total">${e(total)}</p><p>${leftTotal?`Left out: ${leftTotal}`:'No story was left out.'}</p>${leftTotal?`<ul>${left.map(r=>`<li>${e(r.reason)}: ${r.count}</li>`).join('')}</ul>`:''}</section>`;
  }
  function dials(stock,open){
    const score=scoreDial(stock),conf=confidenceDial(stock),o=stock.overall;
    const scoreNote=score.state.name==='scoring'?'<p class="dial-caption">Scoring is still in progress, so this score can change.</p>':'<p class="dial-caption">Tone of the counted stories, newer ones weighing more. Not a price forecast.</p>';
    const queue=conf.state.name==='scoring'?`<p class="dial-caption" role="status">Model queue: ${conf.state.work.active} being scored, ${conf.state.work.queued} waiting.</p>`:'';
    const reach=looked(stock,conf.state),context=reach?`<p class="dial-caption dial-reach">${e(reach)}</p>`:'';
    return `<div class="dial-row">${dialCard('score','Sentiment score',score,open,scoreNote,[['Score',score.value==null?score.main:signed(score.value)],['Band',score.under||'—'],['Stories counted',o.scored_stories]])}${dialCard('confidence','EAF-HAT confidence',conf,open,`${context}<p class="dial-caption">${e(CAPTION)}</p>${queue}`,[['Value',conf.value==null?conf.main:percent(conf.value)],['Stories counted',o.scored_stories],['Smallest number needed',MIN_PAIRS]])}</div>${how(stock,'score',open)}${how(stock,'confidence',open)}`;
  }

  // ---- charts -----------------------------------------------------------------------------------
  const card=(title,body)=>`<section class="news-chart"><h3>${e(title)}</h3>${body}</section>`;
  const empty=message=>`<p class="chart-empty">${e(message)}</p>`;
  function toneCounts(stock){const c=stock.overall.counts;return [['negative','Negative',c.bearish],['neutral','Neutral',c.neutral],['positive','Positive',c.bullish],['none','No label',c.inconclusive+c.unavailable]];}
  function segments(values,width){
    const total=values.reduce((sum,n)=>sum+n,0);let x=0;
    return values.map(n=>{const w=total?n/total*width:0,part={x:round(x),width:round(w)};x+=w;return part;});
  }
  function toneMix(stock){
    const rows=toneCounts(stock),total=rows.reduce((sum,r)=>sum+r[2],0);
    if(!total)return card('Tone mix',empty('No stories to count.'));
    const label='Tone mix: '+rows.map(r=>`${r[1]} ${r[2]}`).join(', ')+'.';
    const parts=segments(rows.map(r=>r[2]),300);
    const bar=svg('0 0 300 22',label,rows.map((r,i)=>parts[i].width?`<rect class="fill-${r[0]}" x="${parts[i].x}" y="1" width="${parts[i].width}" height="20"/>`:'').join(''),'chart-svg');
    return card('Tone mix',`${bar}<ul class="chart-legend">${rows.map(r=>`<li><i class="swatch fill-${r[0]}" aria-hidden="true"></i>${r[1]} ${r[2]}</li>`).join('')}</ul>${table('tone-mix-table','Tone mix',['Tone','Stories'],rows.map(r=>[r[1],r[2]]))}`);
  }
  const PLOT={width:320,height:160,left:34,right:310,top:10,bottom:138};
  const toneY=tone=>round(PLOT.top+(1-(clamp(tone,-1,1)+1)/2)*(PLOT.bottom-PLOT.top));
  function timePoints(stock){
    const end=new Date(stock.as_of_utc).getTime(),hours=stock.window.used_hours||24,start=end-hours*36e5;
    const rows=stock.stories.filter(a=>Number.isFinite(a.stock_sentiment.score)&&a.published_at_utc);
    const top=Math.max(0,...rows.map(a=>a.weight));
    return rows.map(a=>{const at=new Date(a.published_at_utc).getTime();return {story:a,tone:a.stock_sentiment.score,counted:a.weight>0,
      x:round(PLOT.left+clamp((at-start)/(end-start),0,1)*(PLOT.right-PLOT.left)),y:toneY(a.stock_sentiment.score),
      r:a.weight>0&&top?round(3+6*Math.sqrt(a.weight/top)):2.5};}).sort((a,b)=>a.x-b.x);
  }
  function timeline(stock){
    const points=timePoints(stock),missing=stock.stories.length-points.length;
    if(!points.length)return card('Sentiment timeline',empty('No scored stories to plot.'));
    const hours=stock.window.used_hours||24,line=(tone,cls)=>`<line class="${cls}" x1="${PLOT.left}" x2="${PLOT.right}" y1="${toneY(tone)}" y2="${toneY(tone)}"/>`;
    const describe=p=>`${p.story.title} — ${p.story.source_name}, ${v.time(p.story.published_at_utc)}, tone ${signed(p.tone*100)}, ${p.counted?'weight '+percent(p.story.weight):'not counted'}`;
    const body=`<rect class="band-positive" x="${PLOT.left}" width="${PLOT.right-PLOT.left}" y="${toneY(1)}" height="${round(toneY(.15)-toneY(1))}"/><rect class="band-negative" x="${PLOT.left}" width="${PLOT.right-PLOT.left}" y="${toneY(-.15)}" height="${round(toneY(-1)-toneY(-.15))}"/>${line(0,'zero-line')}${line(.15,'band-line')}${line(-.15,'band-line')}${[[1,'+100'],[.15,'+15'],[-.15,'−15'],[-1,'−100']].map(([t,s])=>text(PLOT.left-4,toneY(t)+3,s,'axis','end')).join('')}${text(PLOT.left+4,toneY(1)+12,'Positive band','axis','start')}${text(PLOT.left+4,toneY(-1)-5,'Negative band','axis','start')}${text(PLOT.left,154,hours+' h ago','axis','start')}${text(PLOT.right,154,'now','axis','end')}${points.map(p=>`<circle class="dot ${p.counted?'dot-'+band(p.tone*100):'dot-uncounted'}" cx="${p.x}" cy="${p.y}" r="${p.r}"/>`).join('')}`;
    const label=`Sentiment timeline: ${plural(points.length,'scored story','scored stories')} over ${hours} hours. `+points.map(p=>`${signed(p.tone*100)} at ${v.time(p.story.published_at_utc)}`).join('; ')+'.';
    const hits=points.map((p,i)=>`<button type="button" class="timeline-hit" data-focus-key="dot-${e(p.story.id)}" data-readout="${e(describe(p))}" aria-label="${e(describe(p))}" tabindex="${i===points.length-1?0:-1}" style="left:${round(p.x/PLOT.width*100)}%;top:${round(p.y/PLOT.height*100)}%"></button>`).join('');
    return card('Sentiment timeline',`<div class="timeline-plot">${svg(`0 0 ${PLOT.width} ${PLOT.height}`,label,body,'chart-svg')}${hits}</div><p class="timeline-readout" aria-live="polite">Point at a dot, or focus it and use the arrow keys, to read its headline.</p><p class="news-chart-note">A larger dot has more weight now. A hollow dot is not counted.${missing?` ${plural(missing,'story has','stories have')} no score and ${missing===1?'is':'are'} not plotted.`:''}</p>${table('timeline-table','Sentiment timeline',['Headline','Publisher','Time','Tone','Weight'],points.map(p=>[p.story.title,p.story.source_name,v.time(p.story.published_at_utc),signed(p.tone*100),percent(p.story.weight)]))}`);
  }
  function moved(stock){
    const drivers=[...(stock.explanation.drivers||[])].sort((a,b)=>Math.abs(b.contribution)-Math.abs(a.contribution));
    if(!drivers.length)return card('What moved the score',empty('No story is counted, so nothing moved the score.'));
    const most=Math.max(...drivers.map(d=>Math.abs(d.contribution)))||1;
    const row=d=>{const w=round(Math.abs(d.contribution)/most*98),up=d.contribution>=0;
      return `<li><span class="moved-title">${e(d.title)}</span><svg class="chart-svg moved-bar" viewBox="0 0 200 10" preserveAspectRatio="none" aria-hidden="true" focusable="false"><rect class="${up?'fill-positive':'fill-negative'}" x="${up?100:100-w}" y="1" width="${w}" height="8"/><line class="zero-line" x1="100" x2="100" y1="0" y2="10"/></svg><span class="moved-value">${up?'▲':'▼'} ${signed(d.contribution*100)} points</span></li>`;};
    const group=list=>`<div role="img" aria-label="${e('Stories by weight times tone: '+list.map(d=>`${signed(d.contribution*100)} points, ${d.title}`).join('; ')+'.')}"><ol class="moved-list">${list.map(row).join('')}</ol></div>`;
    return card('What moved the score',`${group(drivers.slice(0,5))}${drivers.length>5?`<details class="chart-more" id="moved-all"><summary>Show all ${drivers.length}</summary>${group(drivers.slice(5))}</details>`:''}${table('moved-table','What moved the score',['Headline','Publisher','Weight','Tone','Points'],drivers.map(d=>[d.title,d.source,percent(d.recency_weight),signed(d.sentiment_score*100),signed(d.contribution*100)]))}`);
  }
  const STAGES=[['fetched','Stories fetched'],['listed_company','Linked to a listed company'],['this_company','Linked to this company'],['in_window','Distinct, in the time window'],['scored','Scored'],['labelled','Given a label'],['counted','Counted']];
  function funnelRows(stock){return STAGES.filter(([key])=>Number.isFinite(stock.funnel?.[key])).map(([key,name])=>[name,stock.funnel[key]]);}
  function funnel(stock){
    const rows=funnelRows(stock);
    if(!rows.length)return card('Coverage funnel',empty('No coverage counts available.'));
    const most=Math.max(1,...rows.map(r=>r[1]));
    const body=rows.map(([name,n],i)=>text(0,i*30+11,name,'axis','start')+text(300,i*30+11,String(n),'axis-count','end')+`<rect class="funnel-track" x="0" y="${i*30+16}" width="300" height="8"/><rect class="funnel-bar" x="0" y="${i*30+16}" width="${round(n?Math.max(2,n/most*300):0)}" height="8"/>`).join('');
    return card('Coverage funnel',`${svg(`0 0 300 ${rows.length*30}`,'Coverage funnel: '+rows.map(r=>`${r[0]} ${r[1]}`).join(', ')+'.',body,'chart-svg')}<p class="news-chart-note">Counts only. “Stories fetched” means stored stories from the last 7 days, and undated ones.</p>${table('funnel-table','Coverage funnel',['Step','Stories'],rows)}`);
  }
  // A three-part bar for one story, in the order negative, neutral, positive.
  function classBar(scores,id){
    if(!scores||![scores.negative,scores.neutral,scores.positive].every(Number.isFinite))return '';
    const names=[['negative','Negative'],['neutral','Neutral'],['positive','Positive']];
    const parts=segments(names.map(([key])=>scores[key]),100);
    const label='EAF-HAT class scores: '+names.map(([key,name])=>`${name.toLowerCase()} ${percent(scores[key])}`).join(', ')+'.';
    return `<div class="class-bar">${`<svg class="chart-svg" viewBox="0 0 100 6" preserveAspectRatio="none" role="img" aria-label="${e(label)}" focusable="false">${names.map(([key],i)=>`<rect class="fill-${key}" x="${parts[i].x}" y="0" width="${parts[i].width}" height="6"/>`).join('')}</svg>`}<p>${names.map(([key,name])=>`${name} ${(scores[key]*100).toFixed(0)}%`).join(' · ')}</p>${table('classes-'+id,'EAF-HAT class scores',['Class','Score'],names.map(([key,name])=>[name,percent(scores[key])]))}</div>`;
  }
  const ABOUT='EAF-HAT is our own research model, published at NetCrypt 2026. Its accuracy results are reported in the paper.';
  function modelNote(stock){
    const version=String(stock.model?.model_version||'').replace(/^sha256:/,'');
    const line=version?`Scored by EAF-HAT, our entity-aware model published at NetCrypt 2026 · checkpoint ${version.slice(0,8)}`:'EAF-HAT is not loaded, so nothing scores the news. No other model is used.';
    return `<p class="chart-model-note">${e(line)}</p><details class="about-model" id="about-model"><summary>About the model</summary><p>${e(ABOUT)}</p></details>`;
  }
  const PATTERNS='<svg class="chart-defs" width="0" height="0" aria-hidden="true" focusable="false"><defs><pattern id="nc-negative" patternUnits="userSpaceOnUse" width="6" height="6" patternTransform="rotate(45)"><rect width="6" height="6" fill="#b4574f"/><rect width="2" height="6" fill="#e9a39b"/></pattern><pattern id="nc-neutral" patternUnits="userSpaceOnUse" width="6" height="6"><rect width="6" height="6" fill="#5c7080"/><circle cx="3" cy="3" r="1.3" fill="#b9c9d4"/></pattern><pattern id="nc-none" patternUnits="userSpaceOnUse" width="6" height="6" patternTransform="rotate(-45)"><rect width="6" height="6" fill="#18252f"/><rect width="1" height="6" fill="#6c7f8c"/></pattern></defs></svg>';
  function dashboard(stock,open=null){
    return `<div class="news-dashboard" data-news-state="${e(paneState(stock).name)}">${PATTERNS}${dials(stock,open)}${toneMix(stock)}${timeline(stock)}${moved(stock)}${funnel(stock)}${modelNote(stock)}</div>`;
  }
  return {MIN_PAIRS,dialAngle,shareAngle,point,arc,band,signed,percent,segments,toneY,timePoints,funnelRows,paneState,scoreDial,confidenceDial,dials,how,toneMix,timeline,moved,funnel,classBar,modelNote,dashboard,CAPTION,ABOUT};
});
