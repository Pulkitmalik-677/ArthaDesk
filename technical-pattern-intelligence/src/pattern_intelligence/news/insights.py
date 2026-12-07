"""Investor reading briefs grounded in available publisher metadata.

No language model, extra article fetch, price forecast or invented business fact.
Categories and reading questions are transparent editorial rules. Quoted facts
remain separate from their general reading context.
"""
import re

from .entities import ENTITIES,link_entities


METHOD='source_grounded_investor_brief_v4'
_ROUNDUP=re.compile(r'^(?:top\s+)?stocks?(?:\s+to)?\s+watch\b|^stocks?\s+in\s+(?:focus|news)\b',re.I)
_FOCUS=re.compile(r'\b(?:watch|focus|radar|among|include|includes|including)\b',re.I)
_ACTION=re.compile(r'\b(?:report(?:s|ed)?|announc(?:e|es|ed)|post(?:s|ed)?|cut(?:s|ting)?|rais(?:e|es|ed)|lower(?:s|ed)?|win(?:s)?|won|secur(?:e|es|ed)|sign(?:s|ed)?|approv(?:e|es|ed)|reject(?:s|ed)?|fac(?:e|es|ed)|launch(?:es|ed)?|expand(?:s|ed)?|appoint(?:s|ed)?|resign(?:s|ed)?|recall(?:s|ed)?|warn(?:s|ed)?|maintain(?:s|ed)?|retain(?:s|ed)?|seek(?:s)?|sought|trim(?:s|med)?|downgrad(?:e|es|ed)|upgrad(?:e|es|ed)|grow(?:s)?|grew|ris(?:e|es)|rose|fall(?:s)?|fell|drop(?:s|ped)?|declin(?:e|es|ed)|surg(?:e|es|ed)|slump(?:s|ed)?|hike(?:s|d)?|reduc(?:e|es|ed)|sell(?:s)?|sold|acquir(?:e|es|ed))\b',re.I)
_BUSINESS=re.compile(r'\b(?:profits?|earnings|revenue|sales|margins?|guidance|outlook|contracts?|orders?|plants?|capacity|hiring|headcount|attrition|results?|buyback|dividend|ipo|deals?|penalt(?:y|ies)|probe|loans?|deposits?|rating|shares?|stock|growth|costs?|production|approval|management|ceo|board|stake|investment)\b',re.I)
_FINANCIAL_NUMBER=re.compile(r'(?:₹|Rs\.?|INR|USD|\$)\s*[\d][\d,.]*(?:\s*(?:crore|cr\b|lakh|million|billion|bn\b))?|\b[\d][\d,.]*\s*(?:%|percent\b|per cent\b|crore\b|lakh\b|million\b|billion\b)',re.I)


def _sentences(text):
    text=re.sub(r'\s+',' ',text or '').strip()
    return [s.strip() for s in re.split(r'(?<!Rs\.)(?<!Dr\.)(?<!Mr\.)(?<=[.!?])\s+(?=[A-Z₹])',text) if len(s.strip())>=12][:12]


def _links(text):return link_entities(text,limit=len(ENTITIES))


def _company_segment(sentence,symbol):
    """Keep a source substring belonging to this mention, not a neighbour's facts."""
    entities=_links(sentence);target=next((e for e in entities if e['symbol']==symbol),None)
    if not target:return None
    earlier=[e for e in entities if e['symbol']!=symbol and e['start']<target['start']]
    later=[e for e in entities if e['symbol']!=symbol and e['start']>target['start']]
    start=target['start'] if earlier else 0
    end=min((e['start'] for e in later),default=len(sentence))
    text=sentence[start:end].strip(' ,;:')
    text=re.sub(r'\s+(?:and|while|whereas|but)\s*$','',text,flags=re.I).rstrip(' ,;:')
    return text or None


def _substantive(text):
    return bool(_BUSINESS.search(text) and (_ACTION.search(text) or _FINANCIAL_NUMBER.search(text)))


def assess_relevance(article,entity):
    """Return mention-only gating + exact source evidence for a selected issuer.

    This rule distinguishes a ticker list from an issuer fact, not factual truth.
    A broad market title can remain eligible when its excerpt contains an actual
    company-specific development. Explicit editorial watchlist titles abstain.
    """
    symbol=entity['symbol'];name=ENTITIES.get(symbol,(entity.get('name',symbol),()))[0]
    headline=article.get('title','');excerpt=article.get('feed_excerpt') or ''
    headline_links=_links(headline)
    named_in_headline=any(e['symbol']==symbol for e in headline_links)
    excerpt_sentences=_sentences(excerpt);evidence=[];focus_only=[];substantive=False
    for sentence in excerpt_sentences:
        segment=_company_segment(sentence,symbol)
        if segment:
            evidence.append({'text':segment,'origin':'publisher_feed_excerpt','attribution':'explicit_company_mention'})
            detail=_substantive(segment);substantive=substantive or detail
            focus_only.append(bool(_FOCUS.search(sentence)) and not detail)
    roundup=bool(_ROUNDUP.search(headline))
    # Headline details also count: an earnings fact must not be mistaken for a
    # bare mention merely because the excerpt is a short stock list.
    headline_segment=_company_segment(headline,symbol)
    if headline_segment:substantive=substantive or _substantive(headline_segment)
    headline_focus_only=bool(headline_segment and _FOCUS.search(headline) and not _substantive(headline_segment))
    mention_only=roundup or bool((evidence or headline_segment) and not substantive and
                               (any(focus_only) or len(_links(excerpt))>1 or headline_focus_only))
    if not evidence and named_in_headline and excerpt_sentences:
        excerpt_symbols={e['symbol'] for e in _links(excerpt)}
        headline_symbols={e['symbol'] for e in headline_links}
        if headline_symbols=={symbol} and not excerpt_symbols-{symbol}:
            evidence=[{'text':s,'origin':'publisher_feed_excerpt','attribution':'publisher_article_context'} for s in excerpt_sentences[:3]]
    if not evidence and headline_segment:
        evidence=[{'text':headline_segment,'origin':'headline','attribution':'explicit_company_mention'}]
    if roundup:
        kind='roundup';basis='This is an editorial stocks-to-watch roundup; naming a company alone does not establish issuer sentiment.'
    elif mention_only:
        kind='mention_only';basis=f'{name} is mentioned within wider market coverage, but the supplied company lines do not describe a separate business development.'
    elif named_in_headline and {e['symbol'] for e in headline_links}=={symbol}:
        kind='direct';basis=f'{name} is named in the headline. The lines below are the available publisher account, not independently verified facts.'
    else:
        kind='contextual';basis=f'{name} appears within wider market or multi-company coverage. Only the company-linked lines below are used for its reading brief.'
    return {'kind':kind,'mention_only':mention_only,'basis':basis,'company_evidence':evidence[:3],
            'excerpt_usable':any(e['origin']=='publisher_feed_excerpt' for e in evidence)}


def _category(article,relevance,symbol):
    headline=article.get('title','');facts=' '.join(e['text'] for e in relevance['company_evidence'])
    text=headline+' '+facts
    if relevance['mention_only']:return ('roundup','Market roundup / mention')
    if re.search(r'\b(?:gmp|gr[ea]y.market premium|listing.day (?:pop|gain|return))\b',headline,re.I):
        return ('market_expectations','Reported market expectations')
    if (re.search(r'\b(?:shares?|stock)\b.{0,90}\b(?:fall|falls|fell|drop|drops|slump|slumps|rise|rises|rose|gain|gains|surge|surges|rally|rallies|decline|declines)\b',headline,re.I)
        or symbol.startswith('^') and re.search(r'\b(?:falls?|fell|drops?|rises?|rose|gains?|surges?)\b',headline,re.I)):
        return ('reported_market_reaction','Reported price movement')
    if re.search(r'\b(?:analysts?|brokerages?|rating|upgrade|downgrade|target price|price target)\b',headline,re.I) or re.search(r'\b(?:analysts?|brokerages?|market experts?)\b',facts,re.I):
        return ('analyst_view','Analyst / expert view')
    if re.search(r'\b(?:guidance|outlook)\b',text,re.I):return ('outlook','Outlook / expectations')
    # A not-for-profit township is not a quarterly profit report. Preserve
    # genuine earnings wording elsewhere rather than matching its negated noun.
    financial_text=re.sub(r'\b(?:not[ -]for[ -]profit|non[ -]?profit)\b','',text,flags=re.I)
    if re.search(r'\b(?:earnings|profits?|quarterly|q[1-4]|results?|revenue|margins?)\b',financial_text,re.I):return ('earnings','Earnings / financial update')
    if re.search(r'\b(?:not[ -]for[ -]profit|non[ -]?profit|charitable|philanthrop\w*|csr|donations?)\b',text,re.I):return ('community','Community / social initiative')
    if re.search(r'\b(?:buyback|dividend|ipo|merger|acquisition|acquires?|stake sale|stock split)\b',text,re.I):return ('corporate_action','Corporate action')
    if re.search(r'\b(?:orders?|contracts?|deal wins?|awarded)\b',text,re.I):return ('orders','Orders / contracts')
    if re.search(r'\b(?:regulator|regulatory|sebi|rbi|approval|probe|penalty|lawsuit|court)\b',text,re.I):return ('regulatory','Regulatory / legal update')
    if re.search(r'\b(?:plant|capacity|launch|production|hiring|headcount|attrition|ceo|appoint|resigns?)\b',text,re.I):return ('operations','Business operations')
    return ('company_update' if relevance['kind']=='direct' else 'market_context','Company update' if relevance['kind']=='direct' else 'Wider market context')


_READING_CONTEXT={
 'market_expectations':('The headline reports an expectation or quoted market premium. It does not establish an actual listing return or a future return for the selected stock.',
     ['Who supplied the quoted expectation, and when?','What does the official offer document establish, separately from the reported premium?']),
 'reported_market_reaction':('This is a report of price movement, not a second independent business catalyst or proof that one headline caused the move.',
     ['What company announcement or filing does the report link to?','Does the source distinguish the business result from the share-price reaction?']),
 'analyst_view':('This is an analyst interpretation. Its assumptions, publication date and underlying company disclosures matter more than treating the opinion as an established outcome.',
     ['Which assumption or estimate changed?','Does the cited company filing support the analyst’s interpretation?']),
 'outlook':('An outlook concerns future expectations. Check whether it comes from management, an analyst or other commentary, and distinguish it from realized performance.',
     ['Who issued this outlook, and was it raised, cut or retained?','Which comparison period and assumptions does the source actually state?']),
 'earnings':('Read revenue, profit and margins together. A result can contain one-off items or a different comparison period; the excerpt alone may not contain that full context.',
     ['What changed against the same quarter last year and the preceding quarter?','Do the exchange filing and management commentary explain one-off items?']),
 'community':('This is a community or social initiative. A foundation or group-brand announcement does not by itself establish a change in the listed company’s earnings or funding obligations.',
     ['Which legal entity is funding or operating the initiative?','Does the source state any commitment by the listed company, and which approvals remain?']),
 'orders':('An announced order or contract is different from revenue already earned. The contract scope, execution period and reported terms are the useful next details to check.',
     ['What value, execution period and conditions does the source actually report?','Has the company confirmed the contract in an exchange filing?']),
 'corporate_action':('The terms, approval stage and effective dates determine what the corporate action means for an existing shareholder; a headline alone does not establish its final outcome.',
     ['What are the announced terms and dates?','Is the action proposed, approved or completed according to the company filing?']),
 'regulatory':('The status and scope of the official decision matter. A proposal, notice, investigation and final order are different stages.',
     ['Is this a proposal, notice, investigation or final decision?','What does the original regulator or exchange document say about this company?']),
 'operations':('An operating update is useful context, but its financial significance needs the company’s stated scale and timeframe; it is not automatically an earnings change.',
     ['What scale and implementation date are actually stated?','Does management quantify the effect in the source or a filing?']),
 'roundup':('A place on a watchlist is a prompt to read the underlying company news, not a bullish or bearish business development on its own.',
     ['Is there a separate company-specific announcement behind this mention?','Can that announcement be found in the company’s exchange disclosures?']),
 'company_update':('Use the source-linked company details below to identify what changed. The available excerpt does not establish a price target or a complete investment case.',
     ['What new company fact is confirmed by the original source?','What detail is missing from the short publisher excerpt?']),
 'market_context':('This is wider market context. A company mention does not by itself establish a change in that company’s operations or future share price.',
     ['Which line directly concerns the selected company?','Is there a separate issuer disclosure beyond the wider market commentary?']),
}


def story_brief(article,entity):
    relevance=assess_relevance(article,entity);category_id,category_label=_category(article,relevance,entity['symbol'])
    evidence=relevance['company_evidence'];excerpt_facts=[e for e in evidence if e['origin']=='publisher_feed_excerpt']
    facts=[] if relevance['mention_only'] else excerpt_facts or evidence
    headline=_company_segment(article.get('title',''),entity['symbol'])
    headline_added=False
    if facts and excerpt_facts and headline and not relevance['mention_only']:
        # Preserve a concrete issuer figure from the headline when the excerpt
        # supplies only background or different figures. Never borrow another
        # company's headline segment; each statement retains its own origin.
        headline_numbers={m.group().lower() for m in _FINANCIAL_NUMBER.finditer(headline)}
        excerpt_numbers={m.group().lower() for fact in excerpt_facts for m in _FINANCIAL_NUMBER.finditer(fact['text'])}
        if headline_numbers-excerpt_numbers:
            facts=[{'text':headline,'origin':'headline','attribution':'explicit_company_mention'},*facts]
            headline_added=True
    # Facts are source substrings. Reading context below is explicitly separate.
    statements=[e['text'] for e in (facts or excerpt_facts)[:2]]
    summary=' '.join(text+'.' if headline_added and i==0 and not text.endswith(('.', '!', '?')) else text
                     for i,text in enumerate(statements)) or article['title']
    context,questions=_READING_CONTEXT[category_id]
    missing=[]
    if not excerpt_facts:missing.append('No usable company-specific publisher excerpt was supplied; open the original report for the missing details.')
    else:missing.append('Only a short publisher feed excerpt is available here; the full report and supporting documents were not read.')
    if relevance['mention_only']:missing.append('The supplied company mention does not establish a separate company-specific development or sentiment vote.')
    numbers=[];seen=set()
    for fact in facts:
        for match in _FINANCIAL_NUMBER.finditer(fact['text']):
            value=match.group().strip();key=(value,fact['text'])
            if key in seen:continue
            seen.add(key);numbers.append({'value':value,'context':fact['text'],'origin':fact['origin']})
    return {'method':METHOD,'category':{'id':category_id,'label':category_label,'basis':'descriptive_editorial_rules_not_model_prediction'},
            'relevance':{k:relevance[k] for k in ('kind','mention_only','basis')},
            'summary':summary,'what_happened':{'text':summary,'basis':'headline_and_publisher_excerpt' if headline_added else 'publisher_excerpt' if excerpt_facts else 'headline_only'},
            'known_facts':facts,'stock_evidence':evidence,
            'reported_numbers':numbers[:6],
            'why_it_matters':{'text':context,'kind':'reading_context_not_company_fact_or_price_forecast'},
            'reading_questions':questions,'missing_details':missing,
            'sentiment_evidence':article.get('stock_sentiment',{}).get('evidence'),
            'note':'Reported facts, classifier tone and reading guidance are separate. No full-article or causal price-impact analysis is claimed.'}


def stock_brief(stories,symbol,window,label,checks):
    name=ENTITIES.get(symbol,(symbol,()))[0]
    relevant=[a for a in stories if not a['investor_brief']['relevance']['mention_only']]
    business=[a for a in relevant if a['investor_brief']['category']['id'] not in {'reported_market_reaction','analyst_view','market_context'}]
    # A reported market reaction is not promoted into a fresh business catalyst.
    leading=(business or relevant or stories)[:3]
    def entry(article):
        return {'id':article['id'],'title':article['title'],'url':article['url'],'source':article['source_name'],
                'published_at_utc':article.get('published_at_utc'),'category':article['investor_brief']['category'],
                'summary':article['investor_brief']['summary'],'direction':article['stock_sentiment']['direction'],
                'relevance':article['investor_brief']['relevance']['kind']}
    if not stories:
        overview=f'No dated {name} coverage was retrieved in the last seven days. There is no source-backed company briefing or stock-news sentiment to report.'
    elif not relevant:
        overview=f'The retrieved {name} coverage consists of market lists or passing mentions. The supplied text does not establish a separate company development, so these mentions do not support a company-news sentiment reading. '+window['note']
    else:
        facts=[a['investor_brief']['summary'] for a in leading[:2]]
        overview=f'{name}: '+' '.join(facts)+f' The classified news balance is {label}. '+window['note']
    known=[]
    for article in leading:
        for fact in article['investor_brief']['known_facts'][:2]:
            known.append({**fact,'id':article['id'],'url':article['url'],'source':article['source_name']})
    ranked=sorted(relevant,key=lambda a:abs(a['contribution']),reverse=True)
    positives=[entry(a) for a in ranked if a['stock_sentiment']['direction']=='bullish'][:3]
    negatives=[entry(a) for a in ranked if a['stock_sentiment']['direction']=='bearish'][:3]
    neutral=[entry(a) for a in relevant if a['stock_sentiment']['direction'] in {'neutral','inconclusive','unavailable'}][:3]
    reading_checks=[w['message'] for w in checks.get('warnings',[])]
    if any(a['investor_brief']['category']['id']=='reported_market_reaction' for a in stories):
        reading_checks.append('Some coverage reports an existing share-price move. It is not a second independent company catalyst or evidence of news causation.')
    if window['expanded']:reading_checks.append('This uses an expanded news window, not a fresh 24-hour signal.')
    return {'method':METHOD,'title':f'{name} — what the news says','overview':overview,
            'developments':[entry(a) for a in leading],'known_facts':known[:5],
            'positive_drivers':positives,'negative_drivers':negatives,'neutral_context':neutral,
            'reading_checks':reading_checks,'window_note':window['note'],
            'selection_policy':'Recent business updates first, then available market/analyst context. Classifier tone is not used to invent business impact.',
            'note':'This is a source-grounded reading brief, not a buy/sell recommendation, verified fact-check or prediction of returns.'}
