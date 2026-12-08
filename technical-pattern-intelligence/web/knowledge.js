/* Investor education works without market data or a signed-in account. */
(function(root,factory){
 const api=factory();
 if(typeof module==='object'&&module.exports)module.exports=api;
 else {root.ArthaInvestorLearning=api;api.mount(root.ArthaLearningData);}
})(typeof globalThis!=='undefined'?globalThis:this,function(){
 const STORE='arthadesk.investor-learning.v1';
 const COPY={
  en:{eyebrow:'INVESTOR LEARNING CENTRE',title:'Understand the market. Read the evidence.',intro:'Start with shares and risk, then learn to read a chart and question a headline. Short lessons, practical examples and knowledge checks — in your language.',language:'Learning language',search:'Search lessons',placeholder:'Try shares, risk, VWAP or news',topic:'Topic',all:'All topics',path:'Your learning path',pathIntro:'Follow the numbered lessons or choose a topic.',continue:'Continue learning',read:'read',checks:'checks passed',local:'A learning aid, not a certification or qualification. Progress stays in this browser and is not an account.',reset:'Reset learning progress',resetConfirm:'Clear only your saved learning progress in this browser?',matches:'lessons',noResults:'No matching lesson. Try a shorter word or another topic.',points:'Key ideas',example:'An example',caution:'Keep in mind',sources:'Read the original guidance',quiz:'Check your understanding',check:'Check answer',choose:'Choose an answer first.',correct:'Correct.',incorrect:'Try again.',mark:'Mark as read',done:'Read — undo',completed:'Read',passed:'Check passed',minute:'min',advanced:'Chart & research reference',advancedNote:'The advanced reference below is currently in English. It explains this workspace and its recognisers; it is separate from the translated lessons.',referenceSearch:'Search the English reference',referencePlaceholder:'Try engulfing, Supertrend or drawdown',referenceCount:'reference notes',catalogMissing:'The recogniser catalog is unavailable. Core lessons and saved reference notes remain available.',education:'Educational material, not a recommendation to buy or sell. Examples are illustrative. Market rules and charges can change; use the linked official guidance.',storageBlocked:'Browser storage is unavailable. You can learn normally, but progress will not persist after this page closes.',readAll:'All lessons marked read. Revisit a knowledge check or explore the reference.',showing:'Showing',of:'of'},
  hi:{eyebrow:'निवेशक अध्ययन केंद्र',title:'बाज़ार समझें। जानकारी को परखें।',intro:'शेयर और जोखिम से शुरुआत करें, फिर चार्ट पढ़ना और खबर की जाँच करना सीखें। अपनी भाषा में छोटे पाठ, उदाहरण और अभ्यास।',language:'सीखने की भाषा',search:'पाठ खोजें',placeholder:'शेयर, जोखिम, VWAP या खबर खोजें',topic:'विषय',all:'सभी विषय',path:'आपकी सीखने की राह',pathIntro:'क्रम से पाठ पढ़ें या अपनी पसंद का विषय चुनें।',continue:'अगला पाठ पढ़ें',read:'पढ़े गए',checks:'अभ्यास सही',local:'यह सीखने में सहायक सामग्री है, प्रमाणपत्र या योग्यता नहीं। प्रगति केवल इसी ब्राउज़र में रहती है और खाता नहीं है।',reset:'सीखने की प्रगति मिटाएँ',resetConfirm:'क्या केवल इस ब्राउज़र में सहेजी गई सीखने की प्रगति मिटाएँ?',matches:'पाठ',noResults:'कोई पाठ नहीं मिला। छोटा शब्द या दूसरा विषय चुनें।',points:'मुख्य बातें',example:'एक उदाहरण',caution:'ध्यान रखें',sources:'मूल मार्गदर्शन पढ़ें',quiz:'अपनी समझ परखें',check:'उत्तर जाँचें',choose:'पहले एक उत्तर चुनें।',correct:'सही उत्तर।',incorrect:'फिर कोशिश करें।',mark:'पढ़ लिया',done:'पढ़ा गया — हटाएँ',completed:'पढ़ा गया',passed:'अभ्यास सही',minute:'मिनट',advanced:'चार्ट और शोध संदर्भ',advancedNote:'नीचे दिया गया उन्नत संदर्भ अभी अंग्रेज़ी में है। यह मंच और पैटर्न पहचानने के नियम समझाता है; यह अनूदित पाठों से अलग है।',referenceSearch:'अंग्रेज़ी संदर्भ खोजें',referencePlaceholder:'engulfing, Supertrend या drawdown खोजें',referenceCount:'संदर्भ नोट',catalogMissing:'पैटर्न सूची उपलब्ध नहीं है। मुख्य पाठ और संदर्भ नोट अभी भी पढ़ सकते हैं।',education:'यह सीखने की सामग्री है, खरीदने या बेचने की सलाह नहीं। उदाहरण केवल समझाने के लिए हैं। बाज़ार के नियम और शुल्क बदल सकते हैं; आधिकारिक मार्गदर्शन पढ़ें।',storageBlocked:'ब्राउज़र में सहेजना उपलब्ध नहीं है। पाठ पढ़ सकते हैं, लेकिन पेज बंद होने पर प्रगति नहीं बचेगी।',readAll:'सभी पाठ पढ़े जा चुके हैं। अभ्यास दोहराएँ या संदर्भ देखें।',showing:'दिखाए गए',of:'में से'},
 };
 const escape=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
 const safeUrl=value=>{try{const u=new URL(value);return u.protocol==='https:'&&!u.username&&!u.password?u.href:null;}catch{return null;}};
 function normalizeState(value,lessons){
  let raw=value;try{if(typeof raw==='string')raw=JSON.parse(raw);}catch{raw=null;}
  if(!raw||typeof raw!=='object'||Array.isArray(raw))raw={};
  const ids=new Set(lessons.map(x=>x.id)),clean=list=>Array.isArray(list)?[...new Set(list.filter(x=>typeof x==='string'&&ids.has(x)))]:[];
  return {language:Object.hasOwn(COPY,raw.language)?raw.language:'en',read:clean(raw.read),quizPass:clean(raw.quizPass)};
 }
 function filterLessons(lessons,language,topic,query){
  const words=String(query||'').normalize('NFKC').trim().toLocaleLowerCase().split(/\s+/).filter(Boolean);
  return lessons.filter(l=>{
   const t=l.translations?.[language];if(!t||topic&&l.topic!==topic)return false;
   const hay=[t.title,t.summary,...(t.keyPoints||[]),t.example,t.caution].join(' ').normalize('NFKC').toLocaleLowerCase();
   return words.every(word=>hay.includes(word));
  }).sort((a,b)=>a.order-b.order);
 }
 function renderLesson(lesson,language,state,topicLabel){
  const t=lesson.translations[language],c=COPY[language],read=state.read.includes(lesson.id),passed=state.quizPass.includes(lesson.id),id=escape(lesson.id);
  const sources=(lesson.sources||[]).map(s=>{const url=safeUrl(s.url);return url?'<a href="'+escape(url)+'" target="_blank" rel="noopener noreferrer">'+escape(s.title)+' ↗</a>':'';}).join('');
  return '<details class="investor-lesson" data-learning-lesson="'+id+'"><summary><span class="learning-order">'+escape(lesson.order)+'</span><span class="learning-title"><small>'+escape(topicLabel)+' · '+escape(lesson.minutes||3)+' '+c.minute+'</small><strong>'+escape(t.title)+'</strong></span><span class="learning-status">'+(read?'✓ '+c.completed:'')+(passed?' · ✓ '+c.passed:'')+'</span></summary><div class="investor-lesson-body"><p class="learning-summary">'+escape(t.summary)+'</p><h4>'+c.points+'</h4><ul>'+t.keyPoints.map(x=>'<li>'+escape(x)+'</li>').join('')+'</ul><div class="learning-example"><h4>'+c.example+'</h4><p>'+escape(t.example)+'</p></div><div class="learning-caution"><h4>'+c.caution+'</h4><p>'+escape(t.caution)+'</p></div><div class="learning-sources"><h4>'+c.sources+'</h4>'+sources+'</div><form class="learning-quiz" data-learning-quiz="'+id+'"><fieldset><legend>'+c.quiz+': '+escape(t.quiz.question)+'</legend>'+t.quiz.options.map((option,i)=>'<label><input type="radio" name="answer" value="'+i+'"> <span>'+escape(option)+'</span></label>').join('')+'</fieldset><button type="submit">'+c.check+'</button><p class="learning-quiz-feedback" aria-live="polite"></p></form><button type="button" class="learning-mark" data-learning-mark="'+id+'" aria-pressed="'+read+'">'+(read?c.done:c.mark)+'</button></div></details>';
 }
 function grade(lesson,language,answer){
  const quiz=lesson.translations[language].quiz,index=Number(answer);
  const numericInput=(typeof answer==='number'&&Number.isInteger(answer))||(typeof answer==='string'&&/^\d+$/.test(answer.trim()));
  const valid=numericInput&&Number.isInteger(index)&&index>=0&&index<quiz.options.length;
  return {valid,correct:valid&&index===quiz.correctIndex,explanation:quiz.explanation};
 }

/* Educational layer: independent of price-feed availability. */
const referenceLessons = [
 ['Entity-aware news tone','News','A headline can be positive for one company and negative for another. ArthaDesk links a curated set of Indian issuer aliases, then scores the headline for that company with EAF-HAT, our entity-aware sentiment model trained on the public SEntFiN headlines.','This is not factual verification or a price forecast. Uncertain and unmatched stories remain visible without invented stock scores.'],
 ['Source identity versus factual verification','News','A registered publisher domain or official regulator channel identifies where a headline came from. Publication and first-seen times and content-version hashes preserve its provenance.','A familiar publisher, a paid X badge or duplicated headlines cannot prove every claim. Reuters/AP/Bloomberg need separately entitled connectors. Public redistribution is not cleared.'],
 ['Reading the stock news panes','News','Select a stock in Markets. Technical, News sentiment and Morning brief follow that selection. Every news headline opens its publisher; Morning brief contains up to ten individual summaries from available publisher excerpts.','A missing or unrelated excerpt uses a labelled headline-only brief. The system does not invent details from an unseen full article.'],
 ['Today’s stock news window','News','Today means the last 24 rolling hours. If that holds fewer than 3 clearly labelled stories, coverage widens to 48, 72, then 168 hours, and older stories weigh less. The window note tells you which period was used.','No retrieved news is not neutral sentiment. Unknown publication times and future-dated items cannot contribute. Coverage includes configured feeds and, when those are thin, a Google News search by company name; it is not every publisher.'],
 ['Explaining the overall news score','News','The overall score averages classified story tone with larger weights for recent news. Open Explain the overall sentiment to see each story’s tone, weight and signed contribution. Contributions reproduce the score at full precision; displayed values are rounded.','A +40/100 reading is text tone, not a 40% chance of a price rise. Fixed 12-hour decay and tone boundaries are research choices, not proven trading settings.'],
 ['When news should not vote','News','Uncertain or unavailable classifications have no aggregate weight. Editorial stocks-to-watch roundups also abstain because naming a company does not establish positive or negative issuer sentiment. Their original classifier output remains available for audit.','Exact duplicate headlines count once. Different wording may still describe the same event; these stories are not independent votes. Small samples and live classification errors remain material limits.'],
 ['Mixed news versus neutral language','News','A neutral total can balance a strongly positive story against a negative one. The reading-quality panel distinguishes mixed coverage from stories that use mostly neutral language.','An average alone hides disagreements. Read individual stories and contributions; a neutral total does not establish low price risk.'],
 ['Would one story change the reading?','News','The stability check removes each classified story in turn and recalculates remaining weights within the same news window. It shows when one story changes the bullish, bearish or neutral label.','This tests the score calculation, not a causal experiment or calibrated probability. A stable score can still rely on incomplete or wrong news.'],
 ['Publisher concentration','News','Two feeds from the same publisher count as one publisher. Publisher weights show whether most of the reading comes from one newsroom rather than broad coverage.','Different publishers may still repeat one event. Publisher count is not a count of independent facts or a guarantee of credibility.'],
 ['Using the right company mention','News','A headline can discuss SBI Life and SBI, or Bank Nifty and Nifty. The system preserves the validated mention and whether it appeared in the headline or publisher excerpt, then scores that observed context.','Curated aliases remain incomplete. Saved dataset metrics used an earlier preparation path and do not establish accuracy for every new live context.'],
 ['Candlestick anatomy','Patterns','The body spans open to close; wicks extend to the high and low. A small body can reflect indecision, but the surrounding trend matters.','Inspect several candles and their range. A green candle alone is not a buy signal.'],
 ['Hammer and shooting star','Patterns','A hammer has a small body near the top and a long lower wick. A shooting star has a small body near the bottom and a long upper wick.','A similar shape after a different preceding trend can receive a different interpretation. Check follow-through; morphology alone does not confirm reversal.'],
 ['Engulfing and harami','Patterns','Engulfing compares two real bodies: the later opposite-colour body surrounds the earlier one. In a harami the later small body sits inside the earlier body.','Body containment is not the same as containing the full high-low range. Inspect the highlighted multi-candle span.'],
 ['Morning star and evening star','Patterns','Three-candle reversal families: a strong initial body, a small middle body and an opposite-direction recovery into the first body.','Gap and body-size rules vary by implementation. Intraday candles do not always have the gaps seen in daily textbook examples.'],
 ['Doji and spinning top','Patterns','A doji has a very small open-close difference. A spinning top has a small body with shadows on both sides.','These describe balance or indecision, not an automatic direction forecast. Multiple labels can describe the same candles.'],
 ['Double tops, bottoms and head-and-shoulders','Patterns','Swing structures compare successive peaks or troughs and the intervening reaction levels.','The structure is developing before a qualifying neckline break. A later invalidation is not erased from the audit history.'],
 ['Triangles, wedges, flags and channels','Patterns','These structures describe boundaries formed by successive swings: converging, sloping or approximately parallel.','Boundary quality and breakout timing matter. A possible breakout can fail; pattern names do not establish targets or success probabilities.'],
 ['Supertrend 20 / 2','Indicators','An ATR-based trend line using a 20-bar volatility estimate and multiplier 2. Green means bullish; red means bearish, independently of the candle body colour. A direction flip is the anchor event in this engine.','Read the four preceding candles plus the flip candle. A provisional flip can disappear before the candle closes. Colour describes direction, not the probability of a winning trade.'],
 ['Support, resistance and polarity','Indicators','Blue support and amber resistance bands come from confirmed swings and selected context-compatible candle-pattern extremes. Their widths freeze when the evidence becomes available. Inspect origin shows the first observable candle, not a backdated signal.','A close through a band proposes a change of role; a later holding test supplies additional evidence. Repeated touches are not independent votes or calibrated confidence. The zones shown on candle inspection use only information known by that close.'],
 ['Shape, context and close confirmation','Evidence','A reversal shape has to be interpreted against the trend before the pattern begins. Hammer and hanging-man geometry can look identical; location and prior trend change their interpretation. A reversal can mean a pause rather than a full opposite trend.','The book-inspired review distinguishes shape from context and later confirmation. Hanging man and inverted hammer use a separate next-close check. Numerical trend and zone thresholds are this project\'s research choices, not universal book rules.'],
 ['MACD 12 / 26 / 9','Indicators','The fast-minus-slow EMA difference is the MACD line. Its 9-period signal average gives a histogram when subtracted from MACD.','A histogram strengthening in the trend direction is context, not independent proof that the trend will continue.'],
 ['SMA and EMA overlays','Indicators','SMA equally weights its lookback; EMA gives greater weight to recent observations. EMA 50 and 200 describe different trend horizons.','50 means bars, not necessarily days. Hiding a line changes only the display, never the analysis. Long EMAs need sufficient history.'],
 ['Three different VWAPs','Indicators','Rolling VWAP uses a moving bar window. Session VWAP restarts at a market session. Event-anchored VWAP starts at the Supertrend transition.','The purple chart line is rolling VWAP 20, not session VWAP. Indices may lack meaningful traded volume; unavailable values must not be invented.'],
 ['RSI, ADX and volume','Indicators','RSI describes the balance of gains and losses. ADX describes trend strength rather than direction. Relative volume compares activity with a reference window.','High RSI is not automatically a sell. ADX filters have not demonstrated an advantage here. Intraday volume comparisons should account for time-of-day seasonality.'],
 ['Shape fit is not probability','Evidence','A heuristic fit score describes agreement with morphology/context rules. Historical win rate counts past outcomes under a specified entry and horizon.','Neither is calibrated ML confidence. Software tests passing do not establish recognition accuracy or profitability.'],
 ['MAE, MFE and drawdown','Evidence','MAE is the worst adverse excursion during one event; MFE is its best favourable excursion. Portfolio drawdown measures decline from an equity peak.','Do not substitute event MAE for account drawdown. Historical returns here are gross unless a cost deduction is explicitly reported.'],
 ['Sample size and honest evaluation','Evidence','A high win rate from two examples is weak evidence. Time-ordered tests and uncertainty intervals help expose overfitting.','The previously inspected holdout is not new evidence. A classifier can score highly by always choosing the majority class.'],
 ['Sockets, cache and forming candles','Provider feed','The visible dashboard receives chart updates by WebSocket, with HTTP fallback. The upstream still requests REST candles periodically; this is not broker tick streaming. A heartbeat proves the connection, not a changing price.','Read the provider, source-bar time, bar-start age and cache state. Source-clock warnings use regular NSE weekday hours, not a verified holiday or halt calendar. Old caches are backfilled before incremental updates; a full-window request still cannot certify every exchange session. Provider cache lifetimes differ from socket update intervals. The last supplied candle remains completion-unverified; updates pause in hidden tabs.'],
 ['How to read this workspace','Evidence','Start with the feed status, then the trend briefing, chart, selected pattern span and historical sample counts.','Use the knowledge search for definitions. No automated order placement or validated forecast is enabled.']
].map(([title,topic,definition,caution])=>({title,topic,definition,caution,
 url:title.startsWith('Supertrend')?'https://www.tradingview.com/support/solutions/43000634738-supertrend/':title.startsWith('SMA')?'https://www.tradingview.com/support/solutions/43000502589-moving-averages/':topic==='Patterns'?'https://ta-lib.github.io/ta-lib-python/func_groups/pattern_recognition.html':null}));


 function mount(data){
  const root=document.querySelector('#investor-learning-root');if(!root)return;
  if(!data?.lessons?.length){root.innerHTML='<p class="learning-empty">Learning content could not load. Reload this page to try again.</p>';return;}
  let storage=null,storageBlocked=false,raw=null;try{storage=window.localStorage;raw=storage.getItem(STORE);}catch{storageBlocked=true;}
  let state=normalizeState(raw,data.lessons),topic='',query='',catalog=[],catalogFailed=false,referenceQuery='',openLesson=null;
  const labels=id=>data.topics.find(t=>t.id===id)?.labels?.[state.language]||id;
  function save(){try{if(!storage)throw Error();storage.setItem(STORE,JSON.stringify(state));}catch{storageBlocked=true;}}
  function progress(){
   const c=COPY[state.language],el=root.querySelector('#learning-progress');
   if(el)el.textContent=state.read.length+'/'+data.lessons.length+' '+c.read+' · '+state.quizPass.length+' '+c.checks;
   const bar=root.querySelector('#learning-progress-bar');if(bar){bar.max=data.lessons.length;bar.value=state.read.length;}
   const warning=root.querySelector('#learning-storage');if(warning)warning.textContent=storageBlocked?c.storageBlocked:c.local;
  }
  function renderReference(){
   const c=COPY[state.language],rows=[...referenceLessons,...catalog].filter(x=>(x.title+' '+x.definition+' '+x.caution).toLocaleLowerCase().includes(referenceQuery.toLocaleLowerCase().trim()));
   root.querySelector('#reference-count').textContent=rows.length+' '+c.referenceCount+(catalogFailed?' · '+c.catalogMissing:'');
   root.querySelector('#reference-results').innerHTML=rows.map(x=>'<details class="lesson"><summary><span>'+escape(x.topic)+' · English</span>'+escape(x.title)+'</summary><p>'+escape(x.definition)+'</p><div class="lesson-caution">'+escape(x.caution)+'</div>'+(safeUrl(x.url)?'<a href="'+escape(safeUrl(x.url))+'" target="_blank" rel="noopener noreferrer">Definition reference ↗</a>':'')+'</details>').join('');
  }
  function renderLessons(){
   const c=COPY[state.language],rows=filterLessons(data.lessons,state.language,topic,query);
   root.querySelector('#knowledge-count').textContent=state.language==='hi'
    ?'कुल '+data.lessons.length+' पाठों में से '+rows.length+' दिखाए गए'
    :c.showing+' '+rows.length+' '+c.of+' '+data.lessons.length+' '+c.matches;
   root.querySelector('#knowledge-results').innerHTML=rows.map(l=>renderLesson(l,state.language,state,labels(l.topic))).join('')||'<p class="learning-empty">'+c.noResults+'</p>';
   if(openLesson){const el=[...root.querySelectorAll('[data-learning-lesson]')].find(x=>x.dataset.learningLesson===openLesson);if(el)el.open=true;}
   progress();
  }
  function render(){
   const c=COPY[state.language];
   root.lang=state.language;
   root.innerHTML='<div class="learning-hero"><div><p class="learning-eyebrow">'+c.eyebrow+'</p><h2 id="knowledge-title">'+c.title+'</h2><p class="learning-intro">'+c.intro+'</p></div><label class="learning-language">'+c.language+'<select id="learning-language" aria-label="'+c.language+'">'+data.languages.map(l=>'<option value="'+escape(l.id)+'" '+(l.id===state.language?'selected':'')+'>'+escape(l.nativeLabel||l.label)+'</option>').join('')+'</select></label></div><div class="learning-layout"><aside class="learning-path" aria-label="'+c.path+'"><p class="learning-eyebrow">01 → '+data.lessons.length+'</p><h3>'+c.path+'</h3><p>'+c.pathIntro+'</p><div id="learning-progress" role="status"></div><progress id="learning-progress-bar" aria-label="'+c.path+'" value="0" max="'+data.lessons.length+'"></progress><button type="button" id="learning-continue">'+c.continue+' →</button><div class="learning-topic-path">'+data.topics.map((t,i)=>'<button type="button" data-learning-topic="'+escape(t.id)+'" aria-pressed="'+(topic===t.id)+'"><span>0'+(i+1)+'</span>'+escape(t.labels[state.language])+'</button>').join('')+'</div><p id="learning-storage"></p><button type="button" id="learning-reset" class="learning-reset">'+c.reset+'</button></aside><div class="learning-main"><div class="learning-controls"><label>'+c.search+'<input id="knowledge-search" type="search" placeholder="'+c.placeholder+'" autocomplete="off" value="'+escape(query)+'"></label><label>'+c.topic+'<select id="knowledge-topic"><option value="">'+c.all+'</option>'+data.topics.map(t=>'<option value="'+escape(t.id)+'" '+(topic===t.id?'selected':'')+'>'+escape(t.labels[state.language])+'</option>').join('')+'</select></label></div><p id="knowledge-count" role="status"></p><div id="knowledge-results" class="investor-lesson-list"></div><p class="learning-education">'+c.education+'</p></div></div><details class="learning-reference"><summary><span>ENGLISH</span><strong>'+c.advanced+'</strong></summary><p>'+c.advancedNote+'</p><label>'+c.referenceSearch+'<input id="reference-search" type="search" placeholder="'+c.referencePlaceholder+'" value="'+escape(referenceQuery)+'"></label><p id="reference-count" role="status"></p><div id="reference-results" class="knowledge-grid" lang="en"></div></details>';
   renderLessons();renderReference();
  }
  root.addEventListener('input',event=>{
   if(event.target.id==='knowledge-search'){query=event.target.value;renderLessons();}
   if(event.target.id==='reference-search'){referenceQuery=event.target.value;renderReference();}
  });
  root.addEventListener('change',event=>{
   if(event.target.id==='learning-language'){state.language=event.target.value;query='';topic='';save();render();root.querySelector('#learning-language').focus();}
   if(event.target.id==='knowledge-topic'){topic=event.target.value;renderLessons();for(const b of root.querySelectorAll('[data-learning-topic]'))b.setAttribute('aria-pressed',String(b.dataset.learningTopic===topic));}
  });
  root.addEventListener('toggle',event=>{const el=event.target;if(el.dataset?.learningLesson&&el.open)openLesson=el.dataset.learningLesson;},true);
  root.addEventListener('click',event=>{
   const mark=event.target.closest('[data-learning-mark]'),topicButton=event.target.closest('[data-learning-topic]');
   if(mark){const id=mark.dataset.learningMark;state.read=state.read.includes(id)?state.read.filter(x=>x!==id):[...state.read,id];save();openLesson=id;renderLessons();root.querySelector('[data-learning-mark="'+id+'"]')?.focus();}
   if(topicButton){topic=topicButton.dataset.learningTopic;root.querySelector('#knowledge-topic').value=topic;renderLessons();for(const b of root.querySelectorAll('[data-learning-topic]'))b.setAttribute('aria-pressed',String(b===topicButton));}
   if(event.target.closest('#learning-continue')){
    const next=[...data.lessons].sort((a,b)=>a.order-b.order).find(l=>!state.read.includes(l.id));
    if(next){topic='';query='';openLesson=next.id;render();const el=root.querySelector('[data-learning-lesson="'+next.id+'"]');el?.scrollIntoView({behavior:'smooth',block:'center'});el?.querySelector('summary').focus();}
    else root.querySelector('#learning-progress').textContent=COPY[state.language].readAll;
   }
   if(event.target.closest('#learning-reset')&&window.confirm(COPY[state.language].resetConfirm)){state={language:state.language,read:[],quizPass:[]};save();render();}
  });
  root.addEventListener('submit',event=>{
   const form=event.target.closest('[data-learning-quiz]');if(!form)return;event.preventDefault();
   const lesson=data.lessons.find(l=>l.id===form.dataset.learningQuiz),choice=new FormData(form).get('answer');
   const feedback=form.querySelector('.learning-quiz-feedback'),c=COPY[state.language];
   if(choice===null){feedback.textContent=c.choose;feedback.className='learning-quiz-feedback';return;}
   const result=grade(lesson,state.language,choice);
   feedback.textContent=(result.correct?c.correct:c.incorrect)+' '+result.explanation;
   feedback.className='learning-quiz-feedback '+(result.correct?'correct':'incorrect');
   if(result.valid&&result.correct&&!state.quizPass.includes(lesson.id)){state.quizPass.push(lesson.id);save();progress();const label=form.closest('details').querySelector('.learning-status');label.textContent=(state.read.includes(lesson.id)?'✓ '+c.completed+' · ':'')+'✓ '+c.passed;}
  });
  render();
  fetch('/api/patterns').then(r=>{if(!r.ok)throw Error('catalog');return r.json();}).then(result=>{
   const names=new Map();for(const p of result.patterns)names.set(p.display_name||p.name,p);
   catalog=[...names].map(([title,p])=>({title,topic:'Patterns',definition:p.family?.includes('price_structure')?'A multi-swing price structure. Review its geometry and lifecycle.':'A candlestick shape. Examine the full candle span and preceding trend.',caution:'Catalog reference, not a detailed rule specification or verified success rate. Use the on-chart evidence and the related family lesson; no direction should be inferred from the name alone.',url:p.source==='ta_lib'?'https://ta-lib.github.io/ta-lib-python/func_groups/pattern_recognition.html':null}));renderReference();
  }).catch(()=>{catalogFailed=true;renderReference();});
 }
 return {mount,normalizeState,filterLessons,renderLesson,grade,escape,safeUrl,COPY,referenceLessons};
});
