"""Read-only answers assembled from one saved news briefing.

Publisher text, classifier arithmetic and general reading guidance stay separate.
No fetch, free-form generation, price inference or user-supplied facts enter here.
"""
from __future__ import annotations

import re

from ..request_policy import is_trade_or_prediction_request


def _citation(story):
    return {"id": story["id"], "title": story["title"], "url": story["url"],
            "source": story.get("source_name", story.get("source", "Publisher"))}


def _texts(values, limit=5):
    result=[]
    for value in values or []:
        text=value.get('text') if isinstance(value,dict) else value
        if isinstance(text,str) and text and text not in result:
            result.append(text)
        if len(result)>=limit:break
    return result


def _response(brief, sections, citations, scope, story_id=None):
    # Retain the plain answer contract for non-HTML and older clients.
    answer=' '.join(' '.join([section.get('title',''),section.get('text',''),
                             *section.get('items',[])]).strip() for section in sections)
    result={'brief_id':brief['brief_id'],'as_of_utc':brief['as_of_utc'],'symbol':brief['symbol'],
            'answer':answer,'sections':sections,'citations':citations,
            'method':'deterministic_source_grounded_digest','answer_scope':scope,
            'forecast_probability':None,'not_fact_checked':True,'language':'en'}
    if story_id is not None:result['story_id']=story_id
    return result


def _story_answer(brief, story):
    reading=story.get('investor_brief',{})
    happened=reading.get('what_happened',{})
    basis=happened.get('basis','headline_only')
    summary=happened.get('text') or story['title']
    facts=_texts(reading.get('known_facts'))
    sections=[{'title':'What this report says','text':summary},
              {'title':'Available source material','text':
               'Headline only: no usable company-specific publisher excerpt was supplied.' if basis=='headline_only'
               else 'This combines the publisher headline with its short feed excerpt. Figures retain their stated context; the full article has not been read.' if basis=='headline_and_publisher_excerpt'
               else 'The details below come from the short publisher feed excerpt. The full article has not been read.'}]
    extra_facts=[fact for fact in facts if fact not in summary]
    if extra_facts:sections.append({'title':'Further reported company details','items':extra_facts})
    relevance=reading.get('relevance',{})
    if relevance.get('mention_only'):
        sections.append({'title':'Company relevance','text':
            'This is a passing company mention or market list. It is excluded from the overall news balance.'})
    elif relevance.get('basis'):
        sections.append({'title':'Company relevance','text':relevance['basis']})
    context=reading.get('why_it_matters',{}).get('text')
    if context:sections.append({'title':'Reading context — not a reported outcome','text':context})
    sentiment=story.get('stock_sentiment',{})
    label=sentiment.get('direction','unavailable')
    if sentiment.get('label') in {'positive','negative','neutral'} and story.get('weight',0)>0:
        tone=(f"The classifier reads this report as {label}. Its contribution to this stock's news tone score is "
              f"{story['contribution']*100:+.1f} points at {story['weight']*100:.1f}% of the scored weight.")
    elif sentiment.get('scoring_state')=='evidence_cut_off':
        tone=('This report does not contribute a sentiment vote: evidence cut off. The model reads a limited length of text, '
              'and every mention of this company falls after that limit.')
    else:
        tone='This report does not contribute a sentiment vote. '+sentiment.get('abstention_reason','The available company-specific classification is uncertain or unavailable.')
    sections.append({'title':'How it affects the news balance','text':tone+
        ' This describes the supplied text, not an expected share-price change.'})
    missing=_texts(reading.get('missing_details'))
    if missing:sections.append({'title':'What this report does not establish','items':missing})
    questions=_texts(reading.get('reading_questions'),3)
    if questions:sections.append({'title':'What to check next','items':questions})
    return _response(brief,sections,[_citation(story)],'story',story['id'])


def _stock_answer(brief, question):
    reading=brief.get('investor_brief',{})
    overall=brief['overall'];score=overall['score']
    sections=[{'title':'What happened','text':reading.get('overview') or brief['morning_brief']['overview']}]
    positive=bool(re.search(r'\b(?:positive|bullish|supporting|upside|good news)\b',question))
    negative=bool(re.search(r'\b(?:negative|bearish|risk|risks|concern|concerns|downside|bad news)\b',question))
    next_checks=bool(re.search(r'\b(?:check next|missing|unknown|questions|watch next|look for)\b',question))
    selected=[]
    if not next_checks:
        groups=[('positive_drivers','Supportive company reports'),('negative_drivers','Concerning company reports')]
        if positive and not negative:groups=groups[:1]
        if negative and not positive:groups=groups[1:]
        for key,title in groups:
            drivers=reading.get(key,[])
            if drivers:
                sections.append({'title':title,'items':[a.get('summary') or a['title'] for a in drivers[:3]]})
                selected.extend(a['id'] for a in drivers[:3])
            elif positive or negative:
                sections.append({'title':title,'text':'No eligible report in this saved briefing supports that side of the news balance.'})
    explanation=(f"The tone score is {score*100:+.1f}/100, the sum of recency-weighted story contributions. "
                 if score is not None else 'No overall tone score is available from eligible company-specific classifications. ')
    explanation+='Unclear classifications and passing company mentions do not vote. This is text sentiment, not price impact or a forecast.'
    sections.append({'title':'Why the news balance reads this way','text':explanation})
    checks=_texts(reading.get('reading_checks'),3)
    for story in brief.get('stories',[]):
        for item in _texts(story.get('investor_brief',{}).get('reading_questions'),2):
            if item not in checks:checks.append(item)
        if len(checks)>=5:break
    if checks:sections.append({'title':'What to check before drawing a conclusion','items':checks[:5]})
    # Include citations for the factual overview as well as requested drivers.
    selected=[a['id'] for a in reading.get('developments',[])]+selected
    stories={a['id']:a for a in brief.get('stories',[])}
    citations=[_citation(stories[i]) for i in dict.fromkeys(selected) if i in stories][:10]
    if not citations:citations=brief['briefing']['citations']
    return _response(brief,sections,citations,'stock')


def explain_brief(brief, question):
    """Answer against the server's frozen snapshot; text never selects a new source."""
    text=question.strip().lower()
    # Deliberately accept only the exact button protocol. Extra instructions,
    # paths, URLs, IDs from another stock and malformed requests fail closed.
    if re.match(r'^explain\s+story\b',text):
        match=re.fullmatch(r'explain\s+story\s+([a-f0-9]{32})',text)
        story=next((a for a in brief.get('stories',[]) if match and a['id']==match[1]),None)
        if story is None:raise LookupError('That story is not in this saved stock briefing. Refresh the news and select a report again.')
        return _story_answer(brief,story)
    citations=brief['briefing']['citations']
    if is_trade_or_prediction_request(text):
        answer='This briefing cannot establish a buy/sell decision or target price. News tone, chart evidence, valuation and execution risk are separate. No combined price forecast is deployed.'
    elif 'evidence_checks' in brief and any(word in text for word in ['stable','reliable','reliability','sensitive','mixed','conflict','remove','confidence','publisher']):
        checks=brief['evidence_checks'];changes=checks['leave_one_out']['label_changes'];tested=checks['leave_one_out']['tested_stories']
        count=brief['overall']['scored_stories'];publishers=checks['publisher_count']
        answer=f"This reading uses {count} classified {'story' if count==1 else 'stories'} from {publishers} {'publisher' if publishers==1 else 'publishers'}. "
        answer+=' '.join(w['message'] for w in checks['warnings'])+' '
        if tested:answer+=f"Removing one story changes the label in {changes} of {tested} checks, after renormalizing the remaining weights. "
        answer+='These are coverage and sensitivity checks, not calibrated confidence, independent corroboration or future price probabilities.'
    elif any(word in text for word in ['verified','credible','source','fake']):
        answer='These are registered publisher feeds or official release channels. Domain identity is screened, but individual claims are not independently fact-checked. Repeated headlines are grouped, not counted as corroboration. An X badge is not truth verification.'
    elif any(word in text for word in ['model','accuracy','eaf','confidence']):
        answer='The active model is EAF-HAT, our own entity-aware model (DeBERTa-v3 with company and aspect attention). It scores the headline for the linked company, with no hint about other companies. Its published numbers come from a headline-disjoint validation and test split of the public SEntFiN headlines, so they do not measure live-news accuracy. Scores are uncalibrated text scores, not price probabilities. If the model files are missing or still loading, no sentiment is shown.'
    elif 'overall' in brief:
        return _stock_answer(brief,text)
    else:
        symbols=', '.join(row['name'] for row in brief['watch'][:3]) or 'no directly linked issuers'
        answer=f"This frozen briefing contains {brief['coverage']['matching_articles']} matching stored headlines and {brief['coverage']['unique_headline_clusters']} distinct normalized headline groups. Leading linked coverage: {symbols}. Read the source headlines below; this digest does not establish causation or future returns."
    return _response(brief,[{'text':answer}],citations,'method')
