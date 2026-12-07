"""Stock-scoped news windows, extractive briefs and faithful additive attribution."""
from datetime import datetime,timezone
import math
import re

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from .entities import link_entities
from .reliability import evidence_checks,tone_label
from .insights import story_brief,stock_brief as build_investor_brief

WINDOWS=(24,48,72,168)
POLICY='stock-news-v9:validated-spans:min3-clear-24-48-72-168h:12h-decay:abstain:investor-reading-brief-v4'
LABELLED={'positive','negative','neutral'}
MINIMUM_PAIRS=3  # below this the confidence dial shows no number


def _left_out_reason(story):
    """Why a listed story casts no vote."""
    value=story['stock_sentiment'];state=value.get('scoring_state')
    if state=='evidence_cut_off':return 'evidence cut off'
    if state=='scoring':return 'still being scored'
    if value.get('label','unavailable')=='unavailable':
        return 'model not available' if state in {'not_available','loading','error'} else 'not scored'
    if story['investor_brief']['relevance']['mention_only']:return 'passing mention only'
    return 'no clear label from EAF-HAT'


def _is_clear(value):
    """A story that casts a vote: a clear label with a usable score."""
    return value.get('label') in LABELLED and value.get('score') is not None and math.isfinite(value['score'])


def _window_hours(dated):
    """The shortest window holding enough clear stories. A thinner week gets the shortest window that lists all of it."""
    if not dated:return None
    newest={}
    for item,entity,age in sorted(dated,key=lambda row:row[2]):newest.setdefault(item['cluster_id'],(entity,age))
    rows=list(newest.values())
    enough=next((hours for hours in WINDOWS
                 if sum(age<=hours and _is_clear(entity['sentiment']) for entity,age in rows)>=MINIMUM_PAIRS),None)
    return enough or next(hours for hours in WINDOWS if all(age<=hours for _,age in rows))


def _confidence(scored):
    """Weighted mean of the highest class probability, over exactly the pairs and weights of the score."""
    if not scored or any(not a['stock_sentiment'].get('class_scores') for a in scored):return None
    return sum(a['weight']*max(a['stock_sentiment']['class_scores'].values()) for a in scored)


def summarize_story(article,target=None):
    """Extract actual feed sentences; never invent details beyond the source."""
    excerpt=article.get('feed_excerpt') or ''
    excerpt=re.sub(r'\s+',' ',excerpt).strip()
    if target and target.casefold() not in excerpt.casefold() and len(link_entities(article['title']))>1:
        return {'text':article['title'],'method':'headline_only',
                'scope':'The available excerpt does not mention this stock; this multi-company story uses its headline only.'}
    sentences=[s.strip() for s in re.split(r'(?<=[.!?])\s+(?=[A-Z0-9₹])',excerpt)
               if len(s.strip())>20 and not re.search(r'^(read more|continue reading|subscribe|copyright)\b',s,re.I)][:12]
    if not sentences:
        return {'text':article['title'],'method':'headline_only','scope':'No usable stock-specific excerpt was available; open the source for the full report.'}
    if len(sentences)>2:
        try:
            vectors=TfidfVectorizer(stop_words='english').fit_transform(sentences)
            similarity=(vectors@vectors.T).toarray();np.fill_diagonal(similarity,0)
            rows=similarity.sum(axis=1);transition=np.divide(similarity,rows[:,None],out=np.full_like(similarity,1/len(sentences)),where=rows[:,None]>0)
            rank=np.ones(len(sentences))/len(sentences)
            for _ in range(24):rank=.15/len(sentences)+.85*transition.T@rank
            relevant=[i for i,sentence in enumerate(sentences) if target and target.casefold() in sentence.casefold()]
            chosen=[max(relevant,key=lambda i:rank[i])] if relevant else []
            chosen+= [int(i) for i in np.argsort(-rank) if i not in chosen][:2-len(chosen)]
            sentences=[sentences[i] for i in sorted(chosen)]
        except ValueError:sentences=sentences[:2]
    text=' '.join(sentences[:2])
    if len(text.split())>80:text=' '.join(text.split()[:80])+'…'
    return {'text':text,'method':'extractive_feed_textrank','scope':'Short extract from the publisher-provided RSS excerpt, not a full-article or causal analysis.'}


def analyse_stock(brief,now=None):
    now=now or datetime.now(timezone.utc)
    symbol=brief['symbol'];dated=[];undated=[];future=0
    for item in brief['articles']:
        entity=next((e for e in item['entities'] if e['symbol']==symbol),None)
        if not entity:continue
        if not item.get('published_at_utc'):undated.append(item);continue
        age=(now-datetime.fromisoformat(item['published_at_utc'])).total_seconds()/3600
        if age<0:future+=1;continue
        if age>WINDOWS[-1]:continue
        dated.append((item,entity,age))
    used=_window_hours(dated)
    selected=[row for row in dated if used is not None and row[2]<=used]
    selected.sort(key=lambda row:row[0]['published_at_utc'],reverse=True)
    # Preserve duplicates as references to a single event, never extra votes.
    stories=[];groups={}
    for item,entity,age in selected:
        key=item['cluster_id']
        if key in groups:
            groups[key]['also_reported_by'].append({'source':item['source_name'],'url':item['url']});continue
        value=entity['sentiment'];label=value.get('label','unavailable')
        direction={'positive':'bullish','negative':'bearish','neutral':'neutral','uncertain':'inconclusive'}.get(label,'unavailable')
        story={**item,'summary':summarize_story(item,entity.get('mention')),'stock_sentiment':{**value,'direction':direction},
               'age_hours':round(age,4),'also_reported_by':[],'weight':0.,'contribution':0.}
        story['investor_brief']=story_brief(story,entity)
        groups[key]=story;stories.append(story)
    scored=[a for a in stories if _is_clear(a['stock_sentiment'])]
    weights=[math.exp(-math.log(2)*a['age_hours']/12) for a in scored]
    total=sum(weights)
    for article,weight in zip(scored,weights):
        article['weight']=weight/total
        article['contribution']=article['weight']*article['stock_sentiment']['score']
    score=sum(a['contribution'] for a in scored) if scored else None
    label=('inconclusive' if any(a['stock_sentiment']['label']=='uncertain' for a in stories) else 'unavailable') if score is None else tone_label(score)
    reliability=evidence_checks(stories,scored,score,label)
    removal_by_id={r['id']:r for r in reliability['leave_one_out']['results']}
    counts={name:sum(a['stock_sentiment']['direction']==name for a in stories) for name in ['bullish','bearish','neutral','inconclusive','unavailable']}
    top=sorted(scored,key=lambda a:abs(a['contribution']),reverse=True)
    drivers=[{'id':a['id'],'title':a['title'],'url':a['url'],'source':a['source_name'],
              'sentiment_score':a['stock_sentiment']['score'],'recency_weight':a['weight'],
              'contribution':a['contribution'],'direction':a['stock_sentiment']['direction'],
              'without_story':removal_by_id[a['id']]} for a in top]
    entries=[{'id':a['id'],'title':a['title'],'url':a['url'],'source':a['source_name'],
              'published_at_utc':a['published_at_utc'],'summary':a['summary'],
              'direction':a['stock_sentiment']['direction'],'investor_brief':a['investor_brief']} for a in stories[:10]]
    if used is None:
        window_note='No dated coverage found in the last 7 days. No news sentiment is invented.'
    elif used==24:window_note='Based on this stock’s news published in the last 24 hours.'
    elif not any(age<=24 for _,_,age in dated):
        window_note=f'No dated stories in the last 24 hours. Expanded to {used} hours; this is not a fresh 24-hour signal.'
    else:
        window_note=(f'Fewer than {MINIMUM_PAIRS} clear stories in the last 24 hours, so older ones are included, back to {used} hours. '
                     'Older stories weigh less; this is not a fresh 24-hour signal.')
    summary=(f"{len(stories)} distinct stories reviewed. News tone: {label.replace('_',' ')}. "
             f"{counts['bullish']} bullish, {counts['bearish']} bearish, {counts['neutral']} neutral and {counts['inconclusive']} inconclusive. "+window_note)
    left={'older than the time window used':len(dated)-len(selected),'repeat of the same headline':len(selected)-len(stories),
          'no publication time':len(undated),'dated in the future':future}
    counted={a['id'] for a in scored}
    for story in stories:
        if story['id'] not in counted:
            reason=_left_out_reason(story);left[reason]=left.get(reason,0)+1
    coverage=brief.get('coverage') or {}
    funnel={'fetched':coverage.get('stored_stories'),'listed_company':coverage.get('stories_naming_a_listed_company'),
            'this_company':coverage.get('matching_articles'),'in_window':len(stories),
            'scored':sum(bool(a['stock_sentiment'].get('class_scores')) for a in stories),
            'labelled':sum((a['stock_sentiment'].get('underlying_model_label') or a['stock_sentiment'].get('label')) in LABELLED for a in stories),
            'counted':len(scored)}
    window={'requested_hours':24,'used_hours':used,'expanded':used not in {None,24},'note':window_note,'undated_excluded':len(undated)}
    investor_brief=build_investor_brief(stories,symbol,window,label,reliability)
    return {'symbol':symbol,'as_of_utc':now.isoformat(),'policy_version':POLICY,
            'window':window,
            'overall':{'label':label,'score':score,'score_scale':'-1 to +1 news tone, not price probability',
                'stories':len(stories),'scored_stories':len(scored),'counts':counts,
                'evidence_quality':'no_evidence' if not scored else 'limited_sample' if len(scored)<3 else 'descriptive_not_calibrated',
                'confidence':{'value':_confidence(scored),'counted_pairs':len(scored),'minimum_pairs':MINIMUM_PAIRS},
                'forecast_probability':None},
            'funnel':funnel,'left_out':[{'reason':reason,'count':count} for reason,count in left.items() if count],
            'explanation':{'method':'exact_additive_news_attribution','formula':'score = sum(normalized_recency_weight × (P_positive − P_negative))',
                'half_life_hours':12,'neutral_band':[-.15,.15],'drivers':drivers,
                'contribution_sum':sum(a['contribution'] for a in scored),
                'note':'Contributions reconstruct the displayed score exactly. Uncertain/missing classifications do not vote. Thresholds/decay are transparent research policies, not learned price-impact estimates or SHAP values. Exact duplicate headlines are one vote; semantic syndication may remain.'},
            'evidence_checks':reliability,'investor_brief':investor_brief,
            'stories':stories,'morning_brief':{'title':'Your stock briefing','overview':investor_brief['overview'],'coverage_summary':summary,'entries':entries,
                'method':'extractive_publisher_feed_summaries','note':'Each entry summarizes available source text. Headline-only entries are explicitly marked; no full articles are scraped.'}}
