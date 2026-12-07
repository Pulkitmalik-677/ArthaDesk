const assert=require('node:assert/strict');
const ui=require('../web/knowledge.js');
const data=require('../web/investor-learning-data.js');
assert.equal(data.lessons.length,24);
assert.deepEqual(Object.keys(ui.COPY).sort(),['en','hi']);
assert.ok(data.lessons.every(l=>!('mr' in l.translations)));
assert.deepEqual(ui.normalizeState({language:'mr',read:[data.lessons[0].id],quizPass:[]},data.lessons),{language:'en',read:[data.lessons[0].id],quizPass:[]});
const ids=data.lessons.map(l=>l.id),orders=data.lessons.map(l=>l.order);
assert.equal(new Set(ids).size,24);
assert.equal(new Set(orders).size,24);
assert.ok(ids.every(id=>/^[a-z0-9-]+$/.test(id)));
assert.deepEqual(data.languages.map(l=>l.id).sort(),['en','hi']);
for(const lesson of data.lessons){
 assert.ok(data.topics.some(t=>t.id===lesson.topic));
 assert.ok(lesson.sources.length&&lesson.sources.every(s=>ui.safeUrl(s.url)));
 for(const language of ['en','hi']){
  const t=lesson.translations[language];
  assert.ok(t.title&&t.summary&&t.example&&t.caution);
  assert.ok(t.keyPoints.length>=2);
  assert.ok(t.quiz.question&&t.quiz.explanation&&t.quiz.options.length===3);
  assert.ok(Number.isInteger(t.quiz.correctIndex)&&t.quiz.correctIndex>=0&&t.quiz.correctIndex<3);
  assert.equal(ui.grade(lesson,language,String(t.quiz.correctIndex)).correct,true);
  assert.equal(ui.grade(lesson,language,String((t.quiz.correctIndex+1)%3)).correct,false);
  assert.equal(ui.grade(lesson,language,'').valid,false);
  assert.equal(ui.grade(lesson,language,null).valid,false);
  assert.equal(ui.grade(lesson,language,undefined).valid,false);
  assert.equal(ui.grade(lesson,language,false).valid,false);
  assert.equal(ui.grade(lesson,language,true).valid,false);
  assert.equal(ui.grade(lesson,language,[]).valid,false);
  assert.equal(ui.grade(lesson,language,[0]).valid,false);
  assert.equal(ui.grade(lesson,language,'99').valid,false);
  if(language!=='en'){
   for(const text of [t.title,t.summary,...t.keyPoints,t.example,t.caution,t.quiz.question,t.quiz.explanation]){
    assert.ok(/[\u0900-\u097f]/.test(text),'translated substantive text contains native script');
   }
  }
 }
}
const dirty=JSON.stringify({language:'__proto__',read:[ids[0],ids[0],'<script>',null],quizPass:[ids[1],42],irrelevant:'ignored'});
assert.deepEqual(ui.normalizeState(dirty,data.lessons),{language:'en',read:[ids[0]],quizPass:[ids[1]]});
assert.deepEqual(ui.normalizeState('{broken',data.lessons),{language:'en',read:[],quizPass:[]});
assert.deepEqual(ui.normalizeState('[]',data.lessons),{language:'en',read:[],quizPass:[]});
const first=data.lessons[0],phrase=first.translations.hi.title;
assert.ok(ui.filterLessons(data.lessons,'hi','',phrase).some(l=>l.id===first.id));
assert.equal(ui.filterLessons(data.lessons,'en','',phrase).length,0,'selected-language search must not pretend English is translated');
assert.ok(ui.filterLessons(data.lessons,'hi',first.topic,'').every(l=>l.topic===first.topic));
assert.equal(ui.filterLessons(data.lessons,'en','','no-match-abcdef1234').length,0);
const before=JSON.stringify(data.lessons);ui.filterLessons(data.lessons,'en','','');assert.equal(JSON.stringify(data.lessons),before);
const hostile=structuredClone(first);hostile.translations.en.title='<script>bad</script>';hostile.translations.en.summary='<img src=x onerror=bad>';
hostile.sources=[{title:'Unsafe',url:'javascript:alert(1)'},{title:'Good',url:'https://www.nseindia.com/'}];
const html=ui.renderLesson(hostile,'en',{read:[],quizPass:[]},'Basics');
assert.ok(html.includes('&lt;script&gt;')&&!html.includes('<script>'));
assert.ok(html.includes('&lt;img')&&!html.includes('<img src=x'));
assert.ok(!html.includes('javascript:'));
assert.ok(html.includes('rel="noopener noreferrer"'));
assert.ok(html.includes('data-learning-quiz=')&&html.includes('type="radio"'));
assert.equal(ui.safeUrl('https://user:secret@example.com/'),null);
assert.ok(ui.referenceLessons.length>=29,'existing English chart/news references retained');
for(const language of ['en','hi'])assert.deepEqual(Object.keys(ui.COPY[language]).sort(),Object.keys(ui.COPY.en).sort());
console.log('Investor learning checks passed:24lessons,2languages,quizcontracts,scopedprogress,localizedsearch,safecontentandretainedreferences.');

// Learning aid, not certification: stated in both languages and shown with the progress panel.
assert.match(ui.COPY.en.local,/learning aid, not a certification/i);
assert.match(ui.COPY.hi.local,/सीखने में सहायक सामग्री है, प्रमाणपत्र या योग्यता नहीं/);
const progressHtml=fs=require('node:fs').readFileSync(__dirname+'/../web/knowledge.js','utf8');
assert.ok(progressHtml.includes('${c.local}')||progressHtml.includes('c.local'),'the line is rendered with the progress panel');
// Every lesson in both languages: one correct answer, distinct options, an explanation, and progress round-trips.
for(const lesson of data.lessons)for(const language of ['en','hi']){
  const q=lesson.translations[language].quiz;
  assert.equal(new Set(q.options).size,q.options.length,lesson.id+' '+language+': options must be distinct');
  assert.ok(q.options.every(o=>o&&o.length>1));
  assert.ok(lesson.translations[language].keyPoints.every(k=>k&&k.length>3));
}
const saved=JSON.stringify({language:'hi',read:[ids[0],ids[5]],quizPass:[ids[2]]});
assert.deepEqual(ui.normalizeState(saved,data.lessons),{language:'hi',read:[ids[0],ids[5]],quizPass:[ids[2]]},'saved progress round-trips unchanged');
console.log('Investor Centre checks passed: learning-aid line in both languages, distinct quiz options and progress round trip.');
