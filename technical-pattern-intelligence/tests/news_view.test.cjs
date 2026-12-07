const assert=require('node:assert/strict'),v=require('../web/news-view.js');
assert.equal(v.safeLink('javascript:alert(1)'),null);
assert.equal(v.safeLink('https://user:pass@example.com'),null);
assert.equal(v.safeLink('https://www.rbi.org.in/'), 'https://www.rbi.org.in/');
assert.equal(v.escape('<script>"bad"</script>'),'&lt;script&gt;&quot;bad&quot;&lt;/script&gt;');
assert.equal(v.tone('confidence_99_percent'),'unscored');
assert.equal(v.filter([{source_id:'one',entities:[{sentiment:{label:'positive'}}]}],'one','negative').length,0);
assert.equal(v.time(null),'Publication time unknown');
assert.ok(v.time('2026-10-23T18:30:00Z').includes('24 Oct'));
assert.ok(v.time('2016-10-05T09:29:14Z').includes('2016'),'stale publication year must not disappear');
const quality=v.evidencePanel({reading:'balanced_opposing_news',publisher_count:1,classified_share:.5,largest_story_weight:1,
  publisher_weights:[{publisher:'<script>publisher</script>',weight:1}],warnings:[{message:'<img src=x>'}],
  leave_one_out:{tested_stories:1,label_changes:1,results:[{title:'<b>headline</b>',score_without_story:null,label_without_story:'unavailable'}]}});
assert.ok(quality.includes('Mixed coverage'));
assert.ok(quality.includes('50% of stories classified'));
assert.ok(quality.includes('Without this story: unavailable'));
assert.ok(quality.includes('&lt;script&gt;publisher&lt;/script&gt;'));
assert.ok(!quality.includes('<script>')&&!quality.includes('<img src=x>'));
assert.equal(v.evidencePanel(null),'');
console.log('News presentation checks passed: escaped text, safe citations, tone filters and IST times.');

// Investor reader contracts, including evidence basis and source-specific answers.
const reader=require('../web/news-reader.js');
const article={
 id:'story-one',title:'Infosys keeps its outlook',url:'https://example.com/report',
 source_name:'Publisher <script>bad</script>',published_at_utc:'2026-10-26T10:00:00Z',
 first_seen_at_utc:'2026-10-26T10:01:00Z',weight:0,contribution:0,
 summary:{text:'Legacy extract about another company',method:'extractive_feed_textrank'},
 stock_sentiment:{direction:'inconclusive',label:'uncertain',input_scope:'headline',
  evidence:'<img src=x onerror=alert(1)>',abstention_reason:'Context mention'},
 investor_brief:{what_happened:{text:'Infosys keeps its outlook',basis:'headline_only'},
  relevance:{kind:'mention_only',mention_only:true,basis:'A company mention in a list'},
  category:{label:'Market roundup'},known_facts:[],reported_numbers:[],
  why_it_matters:{text:'Read the company disclosure first.'},
  reading_questions:['What did the company actually announce?'],
  missing_details:['No company-specific excerpt supplied.']}
};
const storyHtml=reader.story(article);
assert.ok(storyHtml.includes('Context mention · excluded from the news balance'));
assert.ok(storyHtml.includes('Context only'));
assert.ok(storyHtml.includes('Headline only:'),'new evidence basis overrides legacy extractive summary');
assert.ok(storyHtml.includes('Why is this excluded from the news balance?'));
assert.ok(storyHtml.includes('data-explain-story="story-one"'));
assert.ok(storyHtml.includes('&lt;script&gt;')&&!storyHtml.includes('<script>'));
assert.ok(!storyHtml.includes('<img src=x'));
assert.ok(!storyHtml.includes('Legacy extract about another company'));
const direct=structuredClone(article);
direct.id='story-two';direct.stock_sentiment.direction='bullish';
direct.investor_brief.relevance={kind:'direct',mention_only:false,basis:'Company disclosure'};
direct.investor_brief.what_happened={text:'Infosys revenue rose 5%.',basis:'publisher_excerpt'};
direct.investor_brief.reported_numbers=[{value:'5%',context:'Infosys revenue rose 5%.',origin:'publisher_feed_excerpt'}];
assert.ok(reader.story(direct).includes('Direct company report'));
assert.ok(!reader.story(direct).includes('Headline only:'));
assert.ok(reader.story(direct).includes('Figures reported in the source'));
const articles=[article,direct],before=JSON.stringify(articles);
assert.deepEqual(reader.filter(articles,'context').map(a=>a.id),['story-one']);
assert.deepEqual(reader.filter(articles,'bullish').map(a=>a.id),['story-two']);
assert.equal(reader.filter(articles,'all').length,2);
assert.equal(JSON.stringify(articles),before,'display filters must not mutate score inputs');
const stock={stories:articles,overall:{label:'inconclusive',stories:2,scored_stories:1},
 window:{used_hours:48,expanded:true,note:'Expanded to 48h; not a new 24h signal.'},
 investor_brief:{overview:'A company update is available.',reading_checks:['Check the full filing.']},
 morning_brief:{overview:'Old overview'},as_of_utc:'2026-10-26T11:00:00Z'};
assert.ok(reader.result(stock,'','','bullish').includes('overall news balance still uses all eligible reports'));
assert.ok(reader.morning(stock,'Infosys').includes('Headline only —'));
assert.ok(reader.overview(stock).includes('A company update is available.'));
const answerHtml=reader.answer({answer:'legacy',sections:[{title:'What happened',text:'<script>bad</script>',items:['Read the filing.']}],
 citations:[{title:'Unsafe',url:'javascript:alert(1)'},{title:'Report',url:'https://example.com/report'}]});
assert.ok(answerHtml.includes('What happened')&&answerHtml.includes('Read the filing.'));
assert.ok(answerHtml.includes('&lt;script&gt;')&&!answerHtml.includes('<script>'));
assert.ok(!answerHtml.includes('javascript:'));
assert.ok(answerHtml.includes('https://example.com/report'));
console.log('Investor reader checks passed: source facts, context gating, headline-only basis, filters, safe rich answers.');

const xStock={...stock,query_coverage:{supported:true,x:{supported:true,status:'setup_required'}},
 sources:[{id:'x',enabled:false,supported_symbol_count:37,missing_controls:['token_configured','review_manifest_valid']}]};
assert.ok(reader.coverage(xStock).includes('X sources · not connected'));
assert.ok(reader.coverage(xStock).includes('Add your API credential locally'));
assert.ok(!reader.coverage(xStock).includes('latest search received'));
const unsupported=structuredClone(xStock);unsupported.query_coverage.supported=false;
unsupported.query_coverage.x.supported=false;
assert.ok(reader.coverage(unsupported).includes('does not mean there is no news'));
const ready=structuredClone(xStock);ready.sources[0].enabled=true;
ready.sources[0].reviewed_accounts=[{handle:'<script>bad</script>',user_id:'123',identity_source_url:'javascript:alert(1)'}];
ready.query_coverage.x={supported:true,status:'retrieved'};
assert.ok(reader.coverage(ready).includes('latest search received'));
assert.ok(reader.coverage(ready).includes('&lt;script&gt;')&&!reader.coverage(ready).includes('<script>'));
assert.ok(!reader.coverage(ready).includes('javascript:'));
const post=structuredClone(direct);post.source_id='x';post.author_handle='SourceAccount';
post.identity_review={identity_source_url:'https://example.com/social-accounts'};
assert.ok(reader.story(post).includes('What the post says'));
assert.ok(reader.story(post).includes('X post by @SourceAccount'));
assert.ok(reader.story(post).includes('not been independently fact-checked'));
assert.deepEqual(reader.filter([direct,post],'social'),[post]);
assert.deepEqual(reader.filter([direct,post],'publisher'),[direct]);
console.log('X reading checks passed: explicit setup status, unsupported scope, safe identity references and display-only source filters.');


const repeatedFigures=structuredClone(direct);
repeatedFigures.investor_brief.reported_numbers=[
 {value:'5%',context:'Infosys revenue rose 5% to 100 crore.',origin:'publisher_feed_excerpt'},
 {value:'100 crore',context:'Infosys revenue rose 5% to 100 crore.',origin:'publisher_feed_excerpt'},
 {value:'5%',context:'Infosys revenue rose 5% to 100 crore.',origin:'headline'}
];
const figureCopy=JSON.stringify(repeatedFigures);
const figureHtml=reader.story(repeatedFigures);
assert.equal(figureHtml.split('Source excerpt: Infosys revenue rose 5% to 100 crore.').length-1,1);
assert.ok(figureHtml.includes('Headline: Infosys revenue rose 5% to 100 crore.'));
assert.equal(JSON.stringify(repeatedFigures),figureCopy,'grouped display retains every original numeric observation');

// First-seen time beside publisher time, with a tooltip that explains live-blog stamps.
const times=v.storyTimes({published_at_utc:'2026-11-16T02:26:25Z',first_seen_at_utc:'2026-11-16T12:20:18Z'});
assert.ok(times.includes('Published ')&&times.includes('16 Nov'),'publisher time stays visible');
assert.ok(times.includes('First seen ')&&times.includes('(9.9 h after publisher time)'),'late first sight is stated, not hidden');
assert.ok(times.includes('title="')&&times.includes('live blogs'),'tooltip explains live-blog stamps');
assert.ok(times.includes('tabindex="0"'),'tooltip is reachable by keyboard');
assert.ok(times.includes('aria-label="First seen'),'screen readers get the same text');
assert.ok(v.TIME_NOTE.includes('first created')&&v.TIME_NOTE.includes('later of the two'));
const prompt=v.storyTimes({published_at_utc:'2026-11-16T10:00:00Z',first_seen_at_utc:'2026-11-16T10:20:00Z'});
assert.ok(!prompt.includes('after publisher time'),'a short delay is not flagged');
assert.ok(v.storyTimes({published_at_utc:null,first_seen_at_utc:null}).includes('First seen not recorded'));
assert.ok(!v.storyTimes({published_at_utc:'2026-11-16T10:00:00Z',first_seen_at_utc:'<img src=x>'}).includes('<img'),'times are escaped');
const seenArticle={...article,published_at_utc:'2026-10-26T04:00:00Z',first_seen_at_utc:'2026-10-26T10:01:00Z'};
const readerHtml=reader.story(seenArticle);
assert.ok(readerHtml.includes('class="story-seen"')&&readerHtml.includes('(6.0 h after publisher time)'),'story cards show first-seen beside publisher time');
const briefHtml=reader.morning({window:{used_hours:24},morning_brief:{overview:'x'},stories:[{...seenArticle,summary:{text:'s',method:'extractive_feed_textrank'},stock_sentiment:{direction:'neutral'}}]},'Reliance Industries');
assert.ok(briefHtml.includes('class="story-seen"')&&briefHtml.includes('First seen '),'morning brief entries show first-seen beside publisher time');
assert.ok(briefHtml.includes('Published ')&&briefHtml.includes('news-coverage-line'));

// Coverage line for the curated instruments.
assert.ok(v.coverageLine(37).includes('37 curated Indian instruments'));
assert.ok(v.coverageLine(37).includes('Other chart symbols show prices and technical evidence only'));
assert.ok(v.coverageLine().includes('a curated list of Indian instruments'),'no count is invented before the directory loads');
v.setDirectoryCount(37);
assert.ok(v.coverageLine().includes('37 curated'));
v.setDirectoryCount(0);
assert.ok(!/\d/.test(v.coverageLine()),'an invalid count is ignored');
console.log('Morning brief time checks passed: first-seen beside publisher time, tooltip text, keyboard access and coverage line.');

// X readiness: every state renders a plain sentence, never a raw code, and disconnected states list the setup steps.
const xSource={id:'x',enabled:false,missing_controls:['opt_in','token_configured','spend_approved','allowlist_valid','review_manifest_valid'],reviewed_accounts:[]};
const xOff=reader.coverage({...xStock,sources:[xSource],query_coverage:{supported:true,x:{supported:true,status:'setup_required'}}});
assert.ok(xOff.includes('X sources · not connected'));
for(const step of ['Enable X in local settings','Add your API credential locally','Approve API usage costs locally','Choose source account handles','Record the reviewed account IDs'])assert.ok(xOff.includes(step),step);
assert.ok(xOff.includes('X_SETUP.md')&&xOff.includes('Keep credentials out of this page and chat'));
for(const [status,phrase] of [['rate_limited','temporarily limited'],['credentials_rejected','rejected the API credentials'],['entitlement_required','required search access'],
  ['billing_or_quota_required','usage credits or quota'],['connection_unavailable','could not be reached'],['provider_unavailable','temporarily unavailable'],
  ['request_rejected','rejected the search request'],['invalid_response','unexpected response'],['invalid_pagination','unexpected response'],
  ['unavailable','did not complete'],['partial_response','partial result']]){
  const html=reader.coverage({...xStock,sources:[{...xSource,enabled:true,missing_controls:[],reviewed_accounts:[]}],query_coverage:{supported:true,x:{supported:true,status}}});
  assert.ok(html.includes(phrase),status);
  assert.ok(!html.includes(status.replace('_',' '))||status==='unavailable','no raw code is shown: '+status);
  assert.ok(!/<script|onerror=/.test(html));
}
console.log('X state rendering checks passed: disabled, setup steps, rejected credentials, entitlement, rate limit, quota and failures.');

// A stale answer is dropped: the briefing on screen has another ID, or the stock changed.
const asked={requestedId:'a'.repeat(24),requestedSymbol:'INFY.NS',selected:'INFY.NS'};
const answer={brief_id:asked.requestedId};
assert.equal(v.answerIsCurrent({...asked,answer,stock:{brief_id:asked.requestedId}}),true);
assert.equal(v.answerIsCurrent({...asked,answer,stock:{brief_id:'b'.repeat(24)}}),false);
assert.equal(v.answerIsCurrent({...asked,answer,stock:null}),false);
assert.equal(v.answerIsCurrent({...asked,selected:'TCS.NS',answer,stock:{brief_id:asked.requestedId}}),false);
assert.equal(v.answerIsCurrent({...asked,answer:{brief_id:'b'.repeat(24)},stock:{brief_id:asked.requestedId}}),false);
console.log('Stale answer checks passed: changed briefing, changed stock and mismatched answer are dropped.');

// Quick retry continues until nothing is queued, nothing is active and every shown story has its score.
const modelAt=(queued,active)=>({state:'ready',scoring:{queued,active,pending:queued+active}});
const waitingStory=[{stock_sentiment:{scoring_state:'scoring'}}],doneStory=[{stock_sentiment:{scoring_state:'scored'}}];
assert.equal(v.scoringWork(modelAt(0,1),doneStory).unfinished,true);
assert.equal(v.scoringWork(modelAt(4,0),doneStory).unfinished,true);
assert.equal(v.scoringWork(modelAt(0,0),waitingStory).unfinished,true);
assert.equal(v.scoringWork(modelAt(0,0),doneStory).unfinished,false);
assert.equal(v.scoringWork({state:'loading'},[]).unfinished,true);
assert.equal(v.scoringWork({state:'not_available'},waitingStory).unfinished,false);
assert.equal(v.scoringWork({state:'error'},waitingStory).unfinished,false);
console.log('Scoring progress checks passed: queued, active, waiting stories and unavailable model.');

// ---- dials and charts: drawing maths -----------------------------------------------------------
const charts=require('../web/news-charts.js');
assert.equal(charts.dialAngle(-100),0);assert.equal(charts.dialAngle(0),90);assert.equal(charts.dialAngle(100),180);
assert.equal(charts.dialAngle(15),103.5);assert.equal(charts.dialAngle(-15),76.5);assert.equal(charts.dialAngle(400),180);
assert.equal(charts.shareAngle(0),0);assert.equal(charts.shareAngle(.5),90);assert.equal(charts.shareAngle(1.4),180);
assert.deepEqual(charts.point(100,96,76,0),[24,96]);assert.deepEqual(charts.point(100,96,76,90),[100,20]);assert.deepEqual(charts.point(100,96,76,180),[176,96]);
assert.equal(charts.arc(100,96,76,0,180),'M 24 96 A 76 76 0 0 1 176 96');
assert.deepEqual([charts.band(15),charts.band(15.1),charts.band(-15),charts.band(-15.1)],['neutral','positive','neutral','negative']);
assert.equal(charts.signed(-0.04),'0.0');assert.equal(charts.signed(23.44),'+23.4');assert.equal(charts.percent(.7849),'78.5%');
assert.deepEqual(charts.segments([1,0,3],100),[{x:0,width:25},{x:25,width:0},{x:25,width:75}]);
assert.deepEqual(charts.segments([0,0],100),[{x:0,width:0},{x:0,width:0}]);
assert.equal(charts.toneY(1),10);assert.equal(charts.toneY(0),74);assert.equal(charts.toneY(-1),138);

// ---- dials and charts: the pane in its states ---------------------------------------------------
const NOW='2026-12-07T12:00:00+00:00';
function story(id,label,probs,weight,hours,extra={}){
  const direction={positive:'bullish',negative:'bearish',neutral:'neutral',uncertain:'inconclusive',unavailable:'unavailable'}[label];
  const score=probs?probs[2]-probs[0]:null;
  return {id,title:'Story '+id,url:'https://example.com/'+id,source_name:'Publisher',published_at_utc:new Date(Date.parse(NOW)-hours*36e5).toISOString(),
    weight,contribution:weight*(score||0),stock_sentiment:{label,direction,score,class_scores:probs?{negative:probs[0],neutral:probs[1],positive:probs[2]}:undefined,scoring_state:probs?'scored':'not_available',...extra}};
}
function pane(stories,{state='ready',scoring={queued:0,active:0},confidence=null}={}){
  const counted=stories.filter(a=>a.weight>0),score=counted.length?counted.reduce((s,a)=>s+a.contribution,0):null;
  const count=d=>stories.filter(a=>a.stock_sentiment.direction===d).length;
  return {as_of_utc:NOW,window:{used_hours:24},stories,model:{state,scoring,model_version:state==='ready'?'sha256:'+'b865a64e'.repeat(8):null},
    overall:{score,stories:stories.length,scored_stories:counted.length,counts:{bullish:count('bullish'),bearish:count('bearish'),neutral:count('neutral'),inconclusive:count('inconclusive'),unavailable:count('unavailable')},
      confidence:{value:confidence,counted_pairs:counted.length,minimum_pairs:3}},
    explanation:{drivers:counted.map(a=>({id:a.id,title:a.title,url:a.url,source:a.source_name,contribution:a.contribution,recency_weight:a.weight,sentiment_score:a.stock_sentiment.score}))},
    left_out:stories.length>counted.length?[{reason:'no clear label from EAF-HAT',count:stories.length-counted.length}]:[],
    funnel:{fetched:40,listed_company:20,this_company:stories.length+1,in_window:stories.length,scored:counted.length,labelled:counted.length,counted:counted.length}};
}
const dialText=(html,kind)=>html.slice(html.indexOf(`data-dial="${kind}"`),html.indexOf('</button>',html.indexOf(`data-dial="${kind}"`)));
const three=[story('a','positive',[.1,.2,.7],.5,1),story('b','negative',[.8,.1,.1],.3,4),story('c','neutral',[.1,.8,.1],.2,9)];

// Ready with data.
const readyHtml=charts.dashboard(pane(three,{confidence:.75}));
assert.ok(readyHtml.includes('data-news-state="ready"'));
assert.ok(readyHtml.includes('Sentiment score +9.0 on a scale from -100 to +100, Neutral band, from 3 counted stories.'));
assert.ok(readyHtml.includes('EAF-HAT confidence 75.0% on a scale from 0% to 100%, from 3 counted stories.'));
assert.ok(readyHtml.includes('data-angle="98.1"'),'needle at 180 x (9 + 100) / 200');
assert.ok(readyHtml.includes('data-angle="135"'),'75% of the half circle is filled');
assert.ok(readyHtml.includes('Sum of weight × tone: +9.0'));assert.ok(readyHtml.includes('Weighted average of the largest class score: 75.0%'));
assert.ok(readyHtml.includes(charts.CAPTION));assert.ok(readyHtml.includes(charts.ABOUT));assert.ok(readyHtml.includes('50%'));
assert.ok(readyHtml.includes('checkpoint b865a64e'));assert.ok(!readyHtml.includes('b865a64eb865a64e'));
assert.ok(readyHtml.includes('Tone mix: Negative 1, Neutral 1, Positive 1, No label 0.'));
assert.ok(readyHtml.includes('Coverage funnel: Stories fetched 40, Linked to a listed company 20, Linked to this company 4'));
assert.equal(charts.timePoints(pane(three)).length,3);
for(const svg of readyHtml.match(/<svg[^>]*>/g))assert.ok(svg.includes('aria-hidden="true"')||(svg.includes('role="img"')&&svg.includes('aria-label=')),svg);
for(const id of ['dial-table-score','dial-table-confidence','tone-mix-table','timeline-table','moved-table','funnel-table'])assert.ok(readyHtml.includes(`id="${id}"><summary>Show as table</summary>`),id);
assert.ok(/id="dial-how-score"[^>]*hidden>/.test(readyHtml)&&!/id="dial-how-score"[^>]*hidden>/.test(charts.dashboard(pane(three,{confidence:.75}),'score')));
assert.ok(!readyHtml.includes('Show all'),'no toggle for five stories or fewer');
assert.ok(charts.moved(pane([...three,...['d','e','f'].map(id=>story(id,'positive',[.1,.1,.8],.1,2))])).includes('<summary>Show all 6</summary>'));

// Too few stories: no confidence number, greyed.
const fewHtml=charts.dashboard(pane(three.slice(0,2),{confidence:.77}));
assert.ok(fewHtml.includes('data-news-state="few"'));
assert.ok(dialText(fewHtml,'confidence').includes('Too few stories')&&dialText(fewHtml,'confidence').includes('is-muted'));
assert.ok(!fewHtml.includes('77.0%'));assert.ok(fewHtml.includes('2 counted, 3 needed'));
assert.ok(fewHtml.includes('Looked back 7 days: 2 stories name this company and 2 are counted.'),'the card says how far it looked');
assert.ok(!readyHtml.includes('Looked back 7 days'),'no extra line once there are enough');
assert.ok(charts.dashboard(pane([])).includes('Looked back 7 days: no saved feed story names this company.'));
const mixedHtml=charts.dashboard(pane([...three.slice(0,1),story('m','uncertain',[.4,.2,.4],0,50)]));
assert.ok(mixedHtml.includes('Looked back 7 days: 2 stories name this company and 1 is counted. Left out: no clear label from EAF-HAT (1).'));

// Scoring in progress: the state and the queue instead of a confidence number.
const scoringHtml=charts.dashboard(pane([...three,story('w','unavailable',null,0,1,{scoring_state:'scoring'})],{scoring:{queued:5,active:32},confidence:.75}));
assert.ok(scoringHtml.includes('data-news-state="scoring"'));
assert.ok(dialText(scoringHtml,'confidence').includes('Scoring')&&!scoringHtml.includes('75.0%'));
assert.ok(scoringHtml.includes('Model queue: 32 being scored, 5 waiting.'));assert.ok(scoringHtml.includes('this score can change'));

// Model unavailable: no number, no needle, nothing else named as a scorer.
const offHtml=charts.dashboard(pane([story('x','unavailable',null,0,1)],{state:'not_available'}));
assert.ok(offHtml.includes('data-news-state="unavailable"'));
assert.ok(dialText(offHtml,'score').includes('Model not available')&&dialText(offHtml,'confidence').includes('Model not available'));
assert.ok(!offHtml.includes('class="dial-needle"')&&!offHtml.includes('class="dial-arc arc-fill"'));
assert.ok(offHtml.includes('No other model is used.')&&!offHtml.includes('Scored by EAF-HAT'));
assert.ok(offHtml.includes('No scored stories to plot.'));

// Every pair without a label.
const noneHtml=charts.dashboard(pane([story('u','uncertain',[.4,.2,.4],0,2),story('t','uncertain',[.34,.33,.33],0,3)]));
assert.ok(noneHtml.includes('data-news-state="no_label"'));
assert.ok(dialText(noneHtml,'score').includes('No score')&&!noneHtml.includes('class="dial-needle"'));
assert.ok(dialText(noneHtml,'confidence').includes('Too few stories'));
assert.ok(noneHtml.includes('No label 2'));assert.ok(noneHtml.includes('No story is counted, so nothing moved the score.'));
assert.equal((noneHtml.match(/dot-uncounted/g)||[]).length,2);

// Hostile publisher text stays text, in markup and in attributes.
const hostile='"><img src=x onerror=alert(1)><script>alert(2)</script>';
const bad=three.map(a=>({...a,title:hostile,source_name:hostile,url:'javascript:alert(3)'}));
const badPane=pane(bad,{confidence:.75});badPane.left_out=[{reason:hostile,count:1}];
const badHtml=charts.dashboard(badPane,'score')+charts.classBar(bad[0].stock_sentiment.class_scores,hostile);
assert.ok(!badHtml.includes('<img')&&!badHtml.includes('<script')&&!badHtml.includes('href="javascript:'));
assert.ok(badHtml.includes('&lt;img src=x onerror=alert(1)&gt;'));
assert.equal(charts.classBar(undefined,'a'),'');
assert.ok(reader.story({...article,stock_sentiment:{...article.stock_sentiment,class_scores:{negative:.1,neutral:.2,positive:.7}}}).includes('EAF-HAT class scores: negative 10.0%, neutral 20.0%, positive 70.0%.'));
console.log('Dial and chart checks passed: angles and arcs, five pane states, accessible labels, tables and hostile text.');

