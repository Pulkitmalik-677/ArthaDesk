"""Check the running stock desk, independently rebuilding news attribution.

Uses the local API and existing source configuration only. It does not enable
sources, credentials, billing, trading or training. Saves failures as well as passes.
"""
import argparse
from datetime import datetime,timezone
import json
import math
import re
import sys
import time
from urllib.parse import quote,urlsplit

import requests

from pattern_intelligence.settings import ARTIFACTS_DIR

SYMBOLS=('^NSEI','^NSEBANK','RELIANCE.NS','HDFCBANK.NS','INFY.NS')


def check(port):
    base=f'http://127.0.0.1:{port}'
    session=requests.Session();session.trust_env=False
    checks=[];snapshots=[];quotes=None;quote_observations=[];story_explanations=[]
    def record(name,ok,detail=None):
        checks.append({'check':name,'passed':bool(ok),'detail':detail})
        print(f"{'PASS' if ok else 'FAIL'} {name}",flush=True)
    def get(path):
        response=session.get(base+path,timeout=90);response.raise_for_status();return response.json()
    def normalized(text):
        return ' '.join((text or '').split())
    def source_fact(article,fact):
        origin=fact.get('origin')
        source=article['title'] if origin=='headline' else article.get('feed_excerpt') if origin=='publisher_feed_excerpt' else None
        return bool(source and fact.get('text') and normalized(fact['text']) in normalized(source))
    try:
        record('server_reachable',session.get(base+'/health',timeout=10).status_code==200)
        catalog=get('/api/market');symbols={i['symbol'] for i in catalog['instruments']}
        record('indian_market_directory',set(SYMBOLS)<=symbols and not catalog['personal_watchlist'],len(symbols))
        quotes=get('/api/market/quotes?symbols='+quote(','.join(SYMBOLS),safe=''))
        quote_observations.append(quotes)
        # The first response may honestly report a bounded pending job. Reuse
        # the same scope briefly, rather than treating pending as an empty feed.
        for _ in range(3):
            if not any(q.get('refresh_pending') for q in quotes['quotes']):break
            time.sleep(1)
            quotes=get('/api/market/quotes?symbols='+quote(','.join(SYMBOLS),safe=''))
            quote_observations.append(quotes)
        quote_contract=True
        for observation in quote_observations:
            quote_contract=quote_contract and observation.get('quote_poll_seconds')==30
            quote_contract=quote_contract and observation.get('board_cache_seconds')==20
            quote_contract=quote_contract and {q['symbol'] for q in observation['quotes']}==set(SYMBOLS)
            for row in observation['quotes']:
                if row.get('status')=='refresh_pending':
                    quote_contract=quote_contract and row.get('price') is None and row.get('refresh_pending') is True
                    quote_contract=quote_contract and row.get('refresh_state')=='refresh_pending'
                if row.get('price') is not None:
                    quote_contract=quote_contract and row.get('source_timestamp_kind')=='bar_start'
                    quote_contract=quote_contract and bool(row.get('checked_at_utc')) and row.get('close_verified') is False
                    quote_contract=quote_contract and row.get('refresh_state') in (
                        'provider_refresh','saved_cache','stale_saved_data','offline_saved_data')
                    if row.get('provider_observed_at_utc'):
                        quote_contract=quote_contract and datetime.fromisoformat(row['provider_observed_at_utc'])<=datetime.fromisoformat(row['checked_at_utc'])
        record('quote_refresh_state_and_source_clock',quote_contract,
               {'observations':len(quote_observations),'pending_symbols':quotes.get('pending_symbols',[])})
        available=[q for q in quotes['quotes'] if q.get('price') is not None]
        record('actual_reference_quotes',len(available)==len(SYMBOLS) and all(
            q['price']>0 and q['reference_close']>0 and q['provider'] and q['source_at_utc']
            and math.isclose(q['change_percent'],(q['price']/q['reference_close']-1)*100,abs_tol=1e-8)
            for q in available),quotes)
        for symbol in SYMBOLS:
            data=get('/api/news/stock/'+quote(symbol,safe=''));snapshots.append(data)
            rows=data['stories'];o=data['overall'];now=datetime.fromisoformat(data['as_of_utc']);window=data['window']['used_hours']
            social_source=next((s for s in data['sources'] if s['id']=='x'),{})
            social_scope=data.get('query_coverage',{}).get('x',{})
            reviewed_authors={(str(a.get('user_id')),a.get('handle','').lower()) for a in social_source.get('reviewed_accounts',[])}
            social_rows=[a for a in rows if a['source_id']=='x']
            scope_ok=(social_scope.get('symbol')==symbol and social_scope.get('supported') is True
                and social_scope.get('enabled')==social_source.get('enabled')
                and social_scope.get('coverage_complete') is False
                and social_scope.get('coverage_scope')=='selected_supported_symbol')
            if not social_source.get('enabled'):
                # Disabling upstream spending need not erase a previously
                # reviewed saved report; its author must still match the
                # current manifest and retrieval must remain explicitly off.
                scope_ok=scope_ok and bool(social_scope.get('missing_controls'))
            for article in social_rows:
                author=(str(article.get('author_id')),article.get('author_handle','').lower())
                review=article.get('identity_review',{})
                parsed=urlsplit(article['url'])
                scope_ok=scope_ok and author in reviewed_authors and article.get('source_kind')=='social_post'
                scope_ok=scope_ok and article.get('timestamp_kind')=='platform_reported'
                scope_ok=scope_ok and article.get('publisher_attribution')==author[1]
                scope_ok=scope_ok and review.get('method')=='operator_reviewed_id_and_handle'
                scope_ok=scope_ok and review.get('independently_verified') is False
                scope_ok=scope_ok and symbol in article.get('matched_symbols',[])
                scope_ok=scope_ok and parsed.scheme=='https' and parsed.hostname=='x.com'
                scope_ok=scope_ok and bool(re.fullmatch('/'+re.escape(author[1])+r'/status/[0-9]+',parsed.path))
            record(symbol+':x_scope_and_reviewed_author_identity',scope_ok,
                {'status':social_scope.get('status'),'enabled':social_source.get('enabled'),
                 'posts':len(social_rows),'coverage_complete':social_scope.get('coverage_complete')})
            ages=[(now-datetime.fromisoformat(a['published_at_utc'])).total_seconds()/3600 for a in rows]
            record(symbol+':stock_time_scope',data['symbol']==symbol and all(
                any(e['symbol']==symbol for e in a['entities']) and 0<=age<=window for a,age in zip(rows,ages))
                and (window in (24,48,72,168) if rows else window is None)
                and data['window']['expanded']==(window not in (None,24)),data['window'])
            scored=[(a,age) for a,age in zip(rows,ages) if a['stock_sentiment']['label'] in ('positive','negative','neutral') and a['stock_sentiment'].get('score') is not None]
            raw=[2**(-age/12) for _,age in scored];total=sum(raw)
            rebuilt=sum(weight/total*a['stock_sentiment']['score'] for (a,_),weight in zip(scored,raw)) if scored else None
            drivers={d['id']:d for d in data['explanation']['drivers']}
            matches=(o['score'] is None if rebuilt is None else math.isclose(rebuilt,o['score'],abs_tol=1e-5))
            matches=matches and len(drivers)==len(scored) and all(
                math.isclose(drivers[a['id']]['recency_weight'],weight/total,abs_tol=1e-5)
                and math.isclose(drivers[a['id']]['contribution'],weight/total*a['stock_sentiment']['score'],abs_tol=1e-5)
                and math.isclose(a['contribution'],a['weight']*a['stock_sentiment']['score'],abs_tol=1e-10)
                for (a,_),weight in zip(scored,raw))
            matches=matches and math.isclose(data['explanation']['contribution_sum'],rebuilt or 0,abs_tol=1e-5)
            expected=('inconclusive' if any(a['stock_sentiment']['label']=='uncertain' for a in rows) else 'unavailable') if rebuilt is None else 'bullish' if rebuilt>.15 else 'bearish' if rebuilt<-.15 else 'neutral'
            record(symbol+':independent_xai_reconstruction',matches and o['label']==expected and o['scored_stories']==len(scored),
                {'stories':len(rows),'scored':len(scored),'label':o['label'],'rebuilt_score':rebuilt,'displayed_score':o['score']})
            record(symbol+':per_story_evidence',all(
                len(a['content_sha256'])==64 and a['first_seen_at_utc'] and urlsplit(a['url']).scheme=='https'
                and a['summary']['text'] and a['summary']['method'] in ('headline_only','extractive_feed_textrank')
                and (a['summary']['method']!='headline_only' or a['summary']['text']==a['title'])
                and a['stock_sentiment'].get('forecast_probability') is None for a in rows))
            spans_ok=True
            for article in rows:
                entity=next(e for e in article['entities'] if e['symbol']==symbol);value=entity['sentiment']
                if value.get('score') is None:continue
                source_text=article['title'] if value['input_scope']=='headline' else article.get('feed_excerpt','')
                mention_span=value.get('mention_span');evidence_span=value.get('evidence_span')
                spans_ok=spans_ok and mention_span==[entity['start'],entity['end']] and bool(evidence_span)
                if evidence_span:
                    spans_ok=spans_ok and source_text[slice(*evidence_span)]==value['evidence'] and source_text[slice(*mention_span)]==entity['mention']
                spans_ok=spans_ok and value.get('inference_version')==data['model'].get('inference_version')
                spans_ok=spans_ok and entity['point_in_time_evidence']['model_version']==value.get('inference_version')
            record(symbol+':validated_source_spans',spans_ok)
            evidence=data['evidence_checks'];publishers={}
            for (article,_),weight in zip(scored,raw):
                publisher=article['source_name'].split(' · ')[0].strip()
                publishers[publisher]=publishers.get(publisher,0)+weight/total
            observed={p['publisher']:p['weight'] for p in evidence['publisher_weights']}
            record(symbol+':publisher_concentration',observed.keys()==publishers.keys() and evidence['publisher_count']==len(publishers)
                and all(math.isclose(observed[p],w,abs_tol=1e-5) for p,w in publishers.items()))
            alternatives={r['id']:r for r in evidence['leave_one_out']['results']};removal_ok=len(alternatives)==len(scored)
            for article,_ in scored:
                rest=[(a,age) for a,age in scored if a['id']!=article['id']]
                remaining_total=sum(2**(-age/12) for _,age in rest)
                score_without=sum(2**(-age/12)/remaining_total*a['stock_sentiment']['score'] for a,age in rest) if rest else None
                expected_label='unavailable' if score_without is None else 'bullish' if score_without>.15 else 'bearish' if score_without<-.15 else 'neutral'
                actual=alternatives.get(article['id'],{})
                removal_ok=removal_ok and actual.get('label_without_story')==expected_label
                removal_ok=removal_ok and (actual.get('score_without_story') is None if score_without is None else
                    actual.get('score_without_story') is not None and math.isclose(actual['score_without_story'],score_without,abs_tol=1e-5))
            record(symbol+':independent_story_removal_check',removal_ok)
            ids={a['id'] for a in rows};entries=data['morning_brief']['entries']
            record(symbol+':individual_brief_and_no_forecast',len(entries)==min(10,len(rows)) and all(e['id'] in ids and e['summary']['text'] for e in entries)
                and o['forecast_probability'] is None and data['technical_news_fusion']['status']=='not_enabled')
            reader_ok=isinstance(data.get('investor_brief'),dict) and bool(data['investor_brief'].get('overview'))
            for article in rows:
                reading=article.get('investor_brief',{});happened=reading.get('what_happened',{})
                relevance=reading.get('relevance',{});facts=reading.get('known_facts',[])
                evidence_rows=reading.get('stock_evidence',[]);basis=happened.get('basis')
                reader_ok=reader_ok and bool(happened.get('text')) and happened.get('text')==reading.get('summary')
                reader_ok=reader_ok and basis in ('headline_only','publisher_excerpt','headline_and_publisher_excerpt')
                reader_ok=reader_ok and relevance.get('kind') in ('direct','contextual','roundup','mention_only')
                reader_ok=reader_ok and isinstance(relevance.get('mention_only'),bool) and bool(relevance.get('basis'))
                reader_ok=reader_ok and bool(reading.get('category',{}).get('label'))
                reader_ok=reader_ok and reading.get('why_it_matters',{}).get('kind')=='reading_context_not_company_fact_or_price_forecast'
                reader_ok=reader_ok and bool(reading.get('reading_questions')) and bool(reading.get('missing_details'))
                # Verify facts against independently selected source fields, not a
                # classifier label or a fresh call to the briefing implementation.
                reader_ok=reader_ok and all(source_fact(article,fact) for fact in facts+evidence_rows)
                if basis=='headline_only':
                    reader_ok=reader_ok and normalized(happened['text']) in normalized(article['title'])
                    reader_ok=reader_ok and not any(f.get('origin')=='publisher_feed_excerpt' for f in facts)
                else:
                    reader_ok=reader_ok and any(f.get('origin')=='publisher_feed_excerpt' for f in evidence_rows)
                for number in reading.get('reported_numbers',[]):
                    reader_ok=reader_ok and source_fact(article,{'origin':number.get('origin'),'text':number.get('context')})
                    reader_ok=reader_ok and bool(number.get('value')) and number['value'] in number.get('context','')
                if relevance.get('mention_only'):
                    reader_ok=reader_ok and not facts and not reading.get('reported_numbers')
                    reader_ok=reader_ok and article['weight']==0 and article['contribution']==0
            record(symbol+':source_faithful_investor_brief',reader_ok,
                {'tested_stories':len(rows),'coverage':'dated_reports' if rows else 'no_dated_reports'})
            if rows:
                selected=rows[0]
                response=session.post(base+'/api/news/explain',json={
                    'brief_id':data['brief_id'],'question':'Explain story '+selected['id']},timeout=10)
                story_answer=response.json();citations=story_answer.get('citations',[])
                story_explanations.append(story_answer)
                record(symbol+':frozen_single_story_explanation',response.status_code==200
                    and story_answer.get('answer_scope')=='story' and story_answer.get('story_id')==selected['id']
                    and story_answer.get('brief_id')==data['brief_id'] and story_answer.get('symbol')==symbol
                    and len(citations)==1 and citations[0].get('id')==selected['id']
                    and citations[0].get('title')==selected['title'] and citations[0].get('url')==selected['url']
                    and bool(story_answer.get('sections')) and selected['investor_brief']['what_happened']['text'] in story_answer.get('answer','')
                    and story_answer.get('forecast_probability') is None and story_answer.get('not_fact_checked') is True,
                    {'requested_story':selected['id'],'returned_story':story_answer.get('story_id'),
                     'citation_ids':[c.get('id') for c in citations],'section_count':len(story_answer.get('sections',[]))})
        with_stories=[s for s in snapshots if s['stories']]
        record('real_stock_news_present',bool(with_stories),{s['symbol']:s['overall']['stories'] for s in snapshots})
        record('publisher_excerpts_used',any(a['summary']['method']=='extractive_feed_textrank' for s in snapshots for a in s['stories']))
        roundups=[a for s in snapshots for a in s['stories'] if a['stock_sentiment'].get('abstention_reason')]
        record('mention_only_roundups_do_not_vote',all(a['stock_sentiment']['label']=='uncertain' and a['weight']==0 and a['contribution']==0
            and a['stock_sentiment'].get('underlying_model_label') for a in roundups),{'observed_roundup_stories':len(roundups)})
        data=with_stories[-1] if with_stories else snapshots[-1]
        response=session.post(base+'/api/news/explain',json={'brief_id':data['brief_id'],'question':'Explain the overall news sentiment'},timeout=10)
        answer=response.json();ids={a['id'] for a in data['stories']}
        record('frozen_stock_explanation',response.status_code==200 and answer['symbol']==data['symbol'] and answer['brief_id']==data['brief_id']
            and all(c['id'] in ids for c in answer['citations']) and answer['forecast_probability'] is None)
        unknown_number=0
        while f'{unknown_number:032x}' in ids:unknown_number+=1
        unknown_story=f'{unknown_number:032x}'
        record('unknown_story_cannot_fall_back_to_general_answer',session.post(base+'/api/news/explain',json={
            'brief_id':data['brief_id'],'question':'Explain story '+unknown_story},timeout=10).status_code==409)
        record('malformed_story_request_rejected',session.post(base+'/api/news/explain',json={
            'brief_id':data['brief_id'],'question':'Explain story ../../outside'},timeout=10).status_code==409)
        record('restricted_wires_remain_disabled',all(not s['enabled'] for s in data['sources']
            if s['id'] in ('reuters','ap','bloomberg','economic_times')))
        social=next((s for s in data['sources'] if s['id']=='x'),{})
        controls=social.get('controls',{})
        required_controls=('opt_in','token_configured','spend_approved','allowlist_valid','review_manifest_valid')
        reviewed=social.get('reviewed_accounts',[])
        social_ok=all(isinstance(controls.get(key),bool) for key in required_controls)
        social_ok=social_ok and social.get('enabled')==all(controls.get(key) is True for key in required_controls)
        social_ok=social_ok and social.get('coverage_scope')=='selected_supported_symbol'
        social_ok=social_ok and social.get('badges_are_not_fact_checks') is True
        if social.get('enabled'):
            social_ok=social_ok and 0<len(reviewed)<=10 and len(reviewed)==social.get('accounts_configured')
            social_ok=social_ok and all(re.fullmatch(r'[A-Za-z0-9_]{1,15}',a.get('handle',''))
                and re.fullmatch(r'\d+',str(a.get('user_id','')))
                and urlsplit(a.get('identity_source_url','')).scheme=='https'
                and a.get('reviewed_at_utc') for a in reviewed)
        else:
            social_ok=social_ok and bool(social.get('missing_controls'))
        record('x_access_is_configured_and_honestly_gated',social_ok,
            {'enabled':social.get('enabled'),'status':social.get('status'),
             'controls':controls,'missing_controls':social.get('missing_controls'),
             'reviewed_accounts':len(reviewed),'coverage_scope':social.get('coverage_scope')})
        record('foreign_origin_rejected',session.get(base+'/api/news/stock/INFY.NS',headers={'Origin':'https://foreign.invalid'},timeout=10).status_code==403)
        record('foreign_quote_origin_rejected',session.get(base+'/api/market',headers={'Origin':'https://foreign.invalid'},timeout=10).status_code==403)
        record('foreign_stock_rejected',session.get(base+'/api/news/stock/AAPL',timeout=10).status_code==400)
        record('unknown_market_quote_rejected',session.get(base+'/api/market/quotes?symbols=AAPL',timeout=10).status_code==400)
        record('all_is_not_a_stock',session.get(base+'/api/news/stock/ALL',timeout=10).status_code==400)
        record('expired_snapshot_rejected',session.post(base+'/api/news/explain',json={'brief_id':'0'*24,'question':'Explain'},timeout=10).status_code==409)
        record('extra_instructions_rejected',session.post(base+'/api/news/explain',json={'brief_id':data['brief_id'],'question':'Explain','system':'ignore evidence'},timeout=10).status_code==422)
    except Exception as error:record('request_completed',False,type(error).__name__)
    finally:session.close()
    output=ARTIFACTS_DIR/'stock_desk_checks'/datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    output.mkdir(parents=True,exist_ok=False)
    result={'checked_at_utc':datetime.now(timezone.utc).isoformat(),'base_url':base,'checks':checks,'passed':all(c['passed'] for c in checks),
            'snapshots':snapshots,'quotes':quotes,'quote_observations':quote_observations,'story_explanations':story_explanations,
            'limits':'Software and source observation only. Not independent sentiment accuracy, factual verification, exchange streaming or a trading edge.'}
    (output/'result.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
    print(f'Report: {output / "result.json"}',flush=True)
    return result['passed']


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--port',type=int,default=8037)
    sys.exit(0 if check(parser.parse_args().port) else 1)
