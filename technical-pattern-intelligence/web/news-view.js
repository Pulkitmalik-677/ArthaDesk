/* Pure presentation helpers. No external HTML, price targets or invented facts. */
(function(root){
  function escape(value){return String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));}
  function safeLink(value){try{const u=new URL(value);return u.protocol==='https:'&&!u.username&&!u.password?u.href:null;}catch{return null;}}
  function tone(label){return ['positive','negative','neutral','uncertain'].includes(label)?label:'unscored';}
  function filter(items,source,label){return items.filter(a=>(source==='all'||a.source_id===source)&&(label==='all'||a.entities.some(e=>tone(e.sentiment.label)===label)));}
  function time(value){if(!value)return 'Publication time unknown';const d=new Date(value);return Number.isNaN(d.valueOf())?'Time unavailable':new Intl.DateTimeFormat('en-IN',{timeZone:'Asia/Kolkata',day:'2-digit',month:'short',year:'numeric',hour:'2-digit',minute:'2-digit',hour12:false}).format(d)+' IST';}
  function evidencePanel(checks){
    if(!checks)return '';
    const readings={balanced_opposing_news:'Mixed coverage: bullish and bearish stories offset.',neutral_language:'Mostly neutral language.',directional_news_tone:'A directional balance of news tone.',insufficient_evidence:'Not enough classified evidence.'};
    const removals=checks.leave_one_out||{tested_stories:0,label_changes:0,results:[]};
    const sources=(checks.publisher_weights||[]).map(s=>`${escape(s.publisher)} ${(s.weight*100).toFixed(0)}%`).join(' · ');
    return `<section class="news-quality-panel" aria-label="News evidence quality"><p class="desk-kicker">HOW WELL IS THIS READING SUPPORTED?</p><strong>${escape(readings[checks.reading]||'Coverage checks')}</strong><p>${checks.publisher_count} ${checks.publisher_count===1?'publisher':'publishers'} · ${checks.classified_share==null?'No coverage':(checks.classified_share*100).toFixed(0)+'% of stories classified'}${checks.largest_story_weight==null?'':' · top story '+(checks.largest_story_weight*100).toFixed(0)+'% of weight'}</p>${sources?`<p>Publisher weight: ${sources}</p>`:''}${(checks.warnings||[]).map(w=>`<p class="news-evidence-warning">${escape(w.message)}</p>`).join('')}<details id="news-sensitivity"><summary>Would one story change this reading?</summary><p>${removals.label_changes} of ${removals.tested_stories} story-removal checks change the label.</p>${removals.results.map(r=>`<div class="removal-case"><span>${escape(r.title)}</span><strong>Without this story: ${escape(r.label_without_story)}${r.score_without_story==null?'':' ('+(r.score_without_story*100).toFixed(1)+'/100)'}</strong></div>`).join('')}<p>Remaining weights are recalculated after removal. This checks score stability, not what would happen to the share price.</p></details></section>`;
  }
  const TIME_NOTE='Publisher time is the timestamp in the publisher feed. For live blogs and updated pages it can be when the page was first created, while the headline and excerpt may have been rewritten later. First seen is when this app first stored this version of the text. Point-in-time checks use the later of the two.';
  function hoursBetween(a,b){const x=new Date(a),y=new Date(b);return Number.isNaN(x.valueOf())||Number.isNaN(y.valueOf())?null:(y-x)/36e5;}
  function storyTimes(article){
    const published=time(article?.published_at_utc),seen=article?.first_seen_at_utc?time(article.first_seen_at_utc):'not recorded';
    const gap=article?.published_at_utc&&article?.first_seen_at_utc?hoursBetween(article.published_at_utc,article.first_seen_at_utc):null;
    const late=gap!==null&&gap>=1?' ('+(gap>=10?Math.round(gap):gap.toFixed(1))+' h after publisher time)':'';
    return `<span class="story-published">Published ${escape(published)}</span><span class="story-seen" tabindex="0" role="note" title="${escape(TIME_NOTE)}" aria-label="First seen ${escape(seen)}. ${escape(TIME_NOTE)}">First seen ${escape(seen)}${escape(late)} <span aria-hidden="true">ⓘ</span></span>`;
  }
  let directoryCount=null;
  function setDirectoryCount(n){directoryCount=Number.isInteger(n)&&n>0?n:null;}
  function coverageLine(count=directoryCount){
    const scope=Number.isInteger(count)&&count>0?count+' curated Indian instruments (stocks and the NIFTY indices)':'a curated list of Indian instruments';
    return 'News coverage: '+scope+'. Other chart symbols show prices and technical evidence only, with no stock news.';
  }
  // An answer is shown only while the briefing it was made from is still the one on screen.
  function answerIsCurrent({answer,requestedId,requestedSymbol,selected,stock}){
    return selected===requestedSymbol&&stock?.brief_id===requestedId&&answer?.brief_id===requestedId;
  }
  // Scoring is unfinished while jobs are queued or being scored, or while a story in this answer still has no score.
  function scoringWork(model,stories){
    const s=model?.scoring||{},queued=s.queued??s.pending??0,active=s.active??0;
    const waiting=(stories||[]).filter(a=>a.stock_sentiment?.scoring_state==='scoring').length;
    return {queued,active,waiting,unfinished:model?.state==='loading'||(model?.state==='ready'&&(queued+active+waiting>0))};
  }
  const api={escape,safeLink,tone,filter,time,evidencePanel,storyTimes,coverageLine,setDirectoryCount,answerIsCurrent,scoringWork,TIME_NOTE};if(typeof module==='object')module.exports=api;else root.ArthaNewsView=api;
})(typeof globalThis!=='undefined'?globalThis:this);
