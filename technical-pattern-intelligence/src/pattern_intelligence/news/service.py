"""Separate news pipeline: registered sources -> versions -> entity sentiment.

No technical/news probability fusion; no unsourced generated market narrative.
"""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timezone,timedelta
import hashlib
import json
import math
import os
import re
from threading import Lock,Thread
from collections import OrderedDict
from functools import lru_cache
import copy

from .sources import registry,Source
from .feeds import fetch_feed
from .store import NewsStore,STORED_LIMIT
from .sentiment import SentimentEngine
from .entities import ENTITIES,LINK_POLICY,link_entities,resolve_query
from . import search,social
from ..settings import ARTIFACTS_DIR
from ..news_contract import NewsEvidence
from .stock import analyse_stock,MINIMUM_PAIRS
from .insights import assess_relevance
from .answers import explain_brief


def _stable(value):
    """Floats to 4 places, so that unchanged content hashes alike while the clock moves."""
    if isinstance(value,float):return round(value,4)+0.0
    if isinstance(value,dict):return {key:_stable(item) for key,item in value.items()}
    if isinstance(value,(list,tuple)):return [_stable(item) for item in value]
    return value


def _brief_id(content):
    """One ID per answer-relevant content: a changed score, label or weight is a different briefing."""
    text=json.dumps(_stable(content),sort_keys=True,ensure_ascii=False,default=str)
    return hashlib.sha256(text.encode('utf-8')).hexdigest()[:24]


@lru_cache(maxsize=20000)
def _names_listed_company(title,excerpt):
    return bool(link_entities(title,limit=1) or link_entities(excerpt,limit=1))


class NewsService:
    def __init__(self,store=None,sentiment=None,fetcher=None,network_enabled=True):
        self.store=store or NewsStore(ARTIFACTS_DIR/'news/stock_news.sqlite3',seed_from=ARTIFACTS_DIR/'news/news.sqlite3')
        self.sentiment=sentiment or SentimentEngine(cache_db=self.store.path)
        self.fetcher=fetcher or fetch_feed
        self.network_enabled=network_enabled
        self._lock=Lock();self._search_lock=Lock()
        self._snapshots=OrderedDict();self._snapshot_lock=Lock()

    def sources(self,articles=None):
        rows=self.store.articles(STORED_LIMIT) if articles is None else articles
        now=datetime.now(timezone.utc)
        def freshness(source_id):
            stored=[a for a in rows if a['source_id']==source_id]
            dated=[datetime.fromisoformat(a['published_at_utc']) for a in stored if a.get('published_at_utc')]
            recent=sum(0<=(now-date).total_seconds()<=168*3600 for date in dated)
            unknown=sum(not a.get('published_at_utc') for a in stored)
            return {'status':'recent_dated_items' if recent else 'undated_items_only' if unknown else
                    'stale_dated_items' if dated else 'no_stored_items',
                    'recent_dated_items':recent,'undated_items':unknown,
                    'latest_publication_at_utc':max(dated).isoformat() if dated else None,
                    'window_hours':168,'connection_is_not_freshness':True}
        items=[]
        for source in registry():
            saved=self.store.state(source.id)
            items.append({**source.public(),**saved,'status':saved.get('status','not_fetched') if source.enabled else source.access})
        x=social.status();saved=self.store.state('x')
        items.append({**saved,**x,**({'status':saved.get('status','configured')} if x['enabled'] else {})})
        if not self.network_enabled:
            items=[{**s,'enabled':False,'status':'offline_saved_only','reason':'Offline preview: no news requests; saved metadata only.'}
                   if s.get('enabled') else s for s in items]
        items=[{**s,'content_freshness':freshness(s['id'])} for s in items]
        return items

    def refresh(self,symbol=None):
        if not self.network_enabled:return {'status':'offline_saved_only'}
        if not self._lock.acquire(blocking=False):return {'status':'refresh_in_progress'}
        try:
            now=datetime.now(timezone.utc)
            due=[]
            for source in registry():
                if not source.enabled or source.kind=='news_search':continue  # the search runs per company, not on a timer
                state=self.store.state(source.id)
                last=state.get('last_attempt_at_utc')
                if state.get('reader_version')==2 and last and (now-datetime.fromisoformat(last)).total_seconds()<120:continue
                due.append(source)
            with ThreadPoolExecutor(max_workers=4) as pool:list(pool.map(self._refresh_source,due))
            x=self._refresh_x(resolve_query(symbol))
            return {'status':'completed','sources_attempted':len(due),'checked_at_utc':now.isoformat(),'x':x}
        finally:self._lock.release()

    def _x_coverage(self,symbol):
        config=social.status();supported=symbol in ENTITIES
        stored=self.store.state('x:'+symbol) if supported else {}
        if not supported:state='supported_stock_required'
        elif not config['enabled']:state='setup_required'
        else:state=stored.get('status','not_requested')
        if supported and config['enabled'] and self.network_enabled:
            now=datetime.now(timezone.utc)
            own_retry=stored.get('retry_at_utc')
            if not own_retry or now>=datetime.fromisoformat(own_retry):
                shared=self.store.state('x');retry=shared.get('retry_at_utc')
                if (shared.get('status') in {'rate_limited','credentials_rejected','billing_or_quota_required','entitlement_required'}
                    and retry and now<datetime.fromisoformat(retry)):
                    stored={**stored,'retry_at_utc':retry,'shared_source_backoff':True}
                    state=shared['status']
                else:
                    attempted=shared.get('last_attempt_at_utc')
                    if attempted and (now-datetime.fromisoformat(attempted)).total_seconds()<60:
                        stored={**stored,'retry_at_utc':(datetime.fromisoformat(attempted)+timedelta(seconds=60)).isoformat()}
                        state='waiting_for_search_slot'
        return {**stored,'status':state,'supported':supported,'enabled':config['enabled'],
                'symbol':symbol,'missing_controls':config.get('missing_controls',[]),
                'coverage_complete':False,'coverage_scope':'selected_supported_symbol',
                'supported_symbol_count':len(ENTITIES),
                'note':'Reviewed-account search is available for the curated stock catalogue. Unsupported symbols and zero retrieved posts are not proof that no X coverage exists.'}

    def _refresh_x(self,symbol):
        coverage=self._x_coverage(symbol)
        if not coverage['supported'] or not coverage['enabled']:return coverage
        now=datetime.now(timezone.utc);prior=self.store.state('x:'+symbol)
        retry=prior.get('retry_at_utc')
        if retry and now<datetime.fromisoformat(retry):return coverage
        # Switching through many instruments cannot fan out paid searches.
        global_state=self.store.state('x');global_last=global_state.get('last_attempt_at_utc')
        shared_retry=global_state.get('retry_at_utc')
        if (global_state.get('status') in {'rate_limited','credentials_rejected','billing_or_quota_required','entitlement_required'}
            and shared_retry and now<datetime.fromisoformat(shared_retry)):
            return {**coverage,'status':global_state['status'],'retry_at_utc':shared_retry,'shared_source_backoff':True}
        if global_last and (now-datetime.fromisoformat(global_last)).total_seconds()<60:
            return {**coverage,'status':'waiting_for_search_slot',
                    'retry_at_utc':(datetime.fromisoformat(global_last)+timedelta(seconds=60)).isoformat()}
        attempted=now.isoformat()
        try:
            rows,metadata=social.fetch_scoped_posts(symbol)
            source=Source('x','X · Reviewed source accounts','https://api.x.com',('x.com',),
                          'social_post',True,'user_entitled_api')
            counts=self.store.save(source,rows)
            result={**metadata,**counts,'last_attempt_at_utc':attempted,
                    'last_success_at_utc':datetime.now(timezone.utc).isoformat(),'received_items':len(rows),
                    'retry_at_utc':(datetime.now(timezone.utc)+timedelta(seconds=social.POLL_SECONDS)).isoformat()}
        except social.XFetchError as error:
            result={**prior,'status':error.kind,'error_kind':error.kind,'last_attempt_at_utc':attempted,
                    'retry_at_utc':(now+timedelta(seconds=error.retry_after_seconds)).isoformat(),'coverage_complete':False}
        except Exception as error:
            result={**prior,'status':'unavailable','error_kind':type(error).__name__,'last_attempt_at_utc':attempted,
                    'retry_at_utc':(now+timedelta(seconds=social.POLL_SECONDS)).isoformat(),'coverage_complete':False}
        self.store.set_state('x:'+symbol,result)
        self.store.set_state('x',{**result,'last_symbol':symbol})
        return self._x_coverage(symbol)

    def _refresh_source(self,source):
        now=datetime.now(timezone.utc).isoformat();prior=self.store.state(source.id)
        conditional={}
        if prior.get('parser_version')==2:
            if prior.get('etag'):conditional['If-None-Match']=prior['etag']
            if prior.get('last_modified'):conditional['If-Modified-Since']=prior['last_modified']
        try:
            rows,metadata=self.fetcher(source,conditional)
            counts=self.store.save(source,rows or []) if rows is not None else {}
            self.store.set_state(source.id,{**prior,**metadata,**counts,'parser_version':2,'reader_version':2,'status':'retrieved' if rows else 'not_modified' if rows is None else 'empty_feed',
                'last_attempt_at_utc':now,'last_success_at_utc':now,'received_items':len(rows or [])})
        except Exception as error:
            # Never expose exception strings that could contain URLs or credentials.
            self.store.set_state(source.id,{**prior,'reader_version':2,'status':'unavailable','last_attempt_at_utc':now,'error_kind':type(error).__name__})

    @staticmethod
    def _links_for(item,symbol):
        limit=8 if symbol=='ALL' else len(ENTITIES)
        links=[{**e,'mention_scope':'headline'} for e in link_entities(item['title'],limit=limit)]
        if symbol!='ALL' and not any(e['symbol']==symbol for e in links):
            links+= [{**e,'mention_scope':'publisher_feed_excerpt'} for e in link_entities(item.get('feed_excerpt',''),limit=limit) if e['symbol']==symbol]
        if symbol and symbol!='ALL':links=[e for e in links if e['symbol']==symbol]
        return links

    @staticmethod
    def _job(item,entity):
        text=item['title'] if entity['mention_scope']=='headline' else item.get('feed_excerpt','')
        return (text,entity['mention'],(entity['start'],entity['end']),entity['name'])

    def start_scoring(self):
        """Load EAF-HAT in the background, then score every stored story's linked companies (newest first)."""
        if not hasattr(self.sentiment,'warm_up'):return
        self.sentiment.warm_up()
        self.sentiment.backlog='building'
        def backlog():
            import time
            try:
                while self.sentiment.state=='loading':time.sleep(0.5)
                if self.sentiment.state!='ready':return
                jobs=[self._job(item,entity) for item in self.store.articles(STORED_LIMIT) for entity in self._links_for(item,None)]
                for i in range(0,len(jobs),256):
                    self.sentiment.enqueue(jobs[i:i+256]);time.sleep(0.05)
            except Exception:pass
            finally:self.sentiment.backlog='queued'
        Thread(target=backlog,name='eafhat-backlog',daemon=True).start()

    def brief(self,symbol=None,refresh=True,remember=True,score_wait=None):
        symbol=resolve_query(symbol)
        if symbol and symbol!='ALL' and not re.fullmatch(r'\^(?:NSEI|NSEBANK)|[A-Z0-9&-]{1,29}\.NS',symbol):
            raise ValueError('Choose a listed company name, NSE symbol or NIFTY index from the suggestions.')
        refresh_state=self.refresh(symbol) if refresh else {'status':'not_requested'}
        now=datetime.now(timezone.utc)
        stored_articles=self.store.articles(STORED_LIMIT)
        source_states={s['id']:s for s in self.sources(stored_articles)}
        enriched=[];reviewed_x=social.reviewed_accounts()
        staged=[];stored_stories=listed_stories=0;seen_urls=set()
        for item in stored_articles:
            if item['source_id']=='x' and not social.accept_stored_post(item,reviewed_x):continue
            published=item.get('published_at_utc')
            age=(now-datetime.fromisoformat(published)).total_seconds()/3600 if published else None
            if age is not None and age>168:continue
            if item['url'] in seen_urls:continue
            seen_urls.add(item['url'])
            links=self._links_for(item,symbol)
            stored_stories+=1
            listed_stories+=bool(links) or _names_listed_company(item['title'],item.get('feed_excerpt') or '')
            if symbol and symbol!='ALL' and not links:continue
            staged.append((item,links,published,age))
        # Queue every score this view needs at once, so the model scores them in batches.
        if hasattr(self.sentiment,'prime'):
            jobs=[self._job(item,entity) for item,links,_,_ in staged for entity in links]
            if score_wait is None:self.sentiment.prime(jobs)
            else:self.sentiment.prime(jobs,wait_seconds=score_wait)
        for item,links,published,age in staged:
            sentiments=[]
            for entity in links:
                input_text=item['title'] if entity['mention_scope']=='headline' else item.get('feed_excerpt','')
                value={**self.sentiment.analyse(input_text,entity['mention'],span=(entity['start'],entity['end']),entity_name=entity['name']),
                       'input_scope':entity['mention_scope']}
                relevance=assess_relevance(item,entity)
                value={**value,'relevance_kind':relevance['kind'],'relevance_policy':'source_company_relevance_v1'}
                # An editorial list or passing market mention is readable
                # context, not an additional issuer-sentiment vote.
                if value.get('label')!='unavailable' and relevance['mention_only']:
                    value={**value,'underlying_model_label':value['label'],'label':'uncertain',
                           'abstention_reason':relevance['basis']}
                evidence=None
                if published and value.get('score') is not None and value.get('model_version'):
                    evidence=NewsEvidence(entity_id=entity['symbol'],source_url=item['url'],published_at_utc=published,
                        first_seen_at_utc=item['first_seen_at_utc'],content_sha256=item['content_sha256'],
                        entity_sentiment=value['score'],model_version=value.get('inference_version') or value['model_version']).model_dump(mode='json')
                sentiments.append({**entity,'sentiment':value,'point_in_time_evidence':evidence})
            # Identical normalized headlines are grouped for display/aggregation;
            # this is not semantic fact verification or independent corroboration.
            cluster=hashlib.sha256(re.sub(r'[^a-z0-9]+',' ',item['title'].lower()).strip().encode()).hexdigest()[:20]
            enriched.append({**item,'entities':sentiments,'cluster_id':cluster,'age_hours':round(max(0,age),2) if age is not None else None,
                'eligible_for_tone':age is not None and age>=0,
                'source_status':source_states.get(item['source_id'],{}).get('status','unknown')})
        # A newly retrieved, undated notice must not masquerade as breaking news.
        enriched.sort(key=lambda a:(bool(a.get('published_at_utc')),a.get('published_at_utc') or a['first_seen_at_utc']),reverse=True)
        cohorts={};seen=set()
        for item in enriched:
            if not item['eligible_for_tone']:continue
            for entity in item['entities']:
                key=(item['cluster_id'],entity['symbol'])
                row=cohorts.setdefault(entity['symbol'],{'symbol':entity['symbol'],'name':entity['name'],'headlines':0,
                    'positive':0,'negative':0,'neutral':0,'uncertain':0,'source_ids':set(),'weighted':0.,'weight':0.})
                row['source_ids'].add(item['source_id'])
                if key in seen:continue
                seen.add(key);value=entity['sentiment'];row['headlines']+=1
                label=value['label'] if value['label'] in {'positive','negative','neutral'} else 'uncertain'
                row[label]+=1
                if label!='uncertain' and value.get('score') is not None:
                    weight=math.exp(-math.log(2)*item['age_hours']/12)
                    row['weighted']+=weight*value['score'];row['weight']+=weight
        watch=[]
        for row in cohorts.values():
            row['tone_index']=round(row.pop('weighted')/row['weight'],3) if row['weight'] else None
            row.pop('weight');row['source_count']=len(row.pop('source_ids'))
            row['forecast_probability']=None;watch.append(row)
        watch.sort(key=lambda row:row['headlines'],reverse=True)
        # Transparent reading-list priority, not ML relevance or factual ranking.
        candidates=sorted(enriched[:250],key=lambda a:(
            bool(a.get('published_at_utc')),bool(a['entities']) and a.get('age_hours',999) is not None and a['age_hours']<=72,
            a['source_id'] not in {'cnbc','x'},a.get('published_at_utc') or a['first_seen_at_utc']),reverse=True)
        digest=[];digest_clusters=set();publisher_counts={}
        for article in candidates:
            publisher=article['source_name'].split(' · ')[0]
            if article['cluster_id'] in digest_clusters or publisher_counts.get(publisher,0)>=2:continue
            digest.append({'id':article['id'],'title':article['title'],'url':article['url'],'source':article['source_name'],
                           'published_at_utc':article.get('published_at_utc')})
            digest_clusters.add(article['cluster_id']);publisher_counts[publisher]=publisher_counts.get(publisher,0)+1
            if len(digest)==3:break
        sources=list(source_states.values())
        result={'brand':'ArthaDesk','as_of_utc':now.isoformat(),'symbol':symbol or 'ALL','articles':enriched[:250],
            'refresh':refresh_state,'upstream_refresh_seconds':120,
            'coverage':{'visible_articles':min(len(enriched),250),'matching_articles':len(enriched),
                'stored_stories':stored_stories,'stories_naming_a_listed_company':listed_stories,'source_feeds_available':sum(s['status'] in {'retrieved','not_modified'} for s in sources),
                'source_feeds_with_recent_dated_items':sum(s.get('enabled',False) and s['content_freshness']['recent_dated_items']>0 for s in sources),
                'unique_headline_clusters':len({a['cluster_id'] for a in enriched}),
                'entity_aliases':len(ENTITIES),'scope':'Registered publisher metadata, not all news or verified facts'},
            'query_coverage':{'supported':symbol=='ALL' or symbol in ENTITIES,
                'x':self._x_coverage(symbol),
                'message':'Direct supported issuer mentions only.' if symbol in ENTITIES else
                    'Market-wide registered feeds.' if symbol=='ALL' else
                    'This symbol is not yet in the curated news-linking catalogue. Empty results do not establish that it has no news.'},
            'supported_symbols':[{'symbol':key,'name':value[0]} for key,value in ENTITIES.items()],
            'watch':watch[:30],'sources':sources,'model':self.sentiment.status(),
            'entity_link_policy':LINK_POLICY,
            'briefing':{'method':'extractive_source_headlines','citations':digest,
                'selection_policy':'Dated items first; recent linked issuers, Indian sources, then recency. Exact-headline deduplication; at most two entries from one publisher. Not factual/market-impact ranking.',
                'note':'Source headlines, not a generated causal explanation. Source identity, factual truth, sentiment and future returns are distinct.'},
            'technical_news_fusion':{'status':'not_enabled','forecast_probability':None},
            'limits':['Personal, noncommercial local news reader; public redistribution is not cleared.',
                'Entity aliases are curated, incomplete and can miss mentions; unmatched stories have no stock sentiment.',
                'Repeated headlines and publisher feeds are not independent votes. Tone is not a price forecast.',
                'X and licensed agency content need separate credentials/entitlements. Sources can be stale or unavailable.']}
        result['brief_id']=_brief_id({'symbol':result['symbol'],
            'model_version':result['model']['model_version'],'inference_version':result['model'].get('inference_version'),
            'entity_link_policy':LINK_POLICY,
            'articles':[{**{key:a.get(key) for key in ('id','title','url','source_name','eligible_for_tone')},
                         'entities':[[e['symbol'],e['sentiment']] for e in a['entities']]} for a in result['articles']],
            'watch':result['watch'],'citations':result['briefing']['citations'],
            'counts':[result['coverage']['matching_articles'],result['coverage']['unique_headline_clusters']]})
        if remember:self._remember(result,now)
        return result

    def _remember(self,result,when):
        with self._snapshot_lock:
            self._snapshots[result['brief_id']]=(when,copy.deepcopy(result))
            self._snapshots.move_to_end(result['brief_id'])
            while len(self._snapshots)>24:self._snapshots.popitem(last=False)

    def _search_if_thin(self,symbol,result):
        """Search by company name when its scored stories are too few. True when new stories were saved."""
        if not self.network_enabled or symbol not in ENTITIES:return False
        if os.environ.get('ARTHADESK_NEWS_SEARCH','').strip().lower() in {'off','0','false'}:return False
        # Wait until the model has read what is already here, or every company would look thin.
        if getattr(self.sentiment,'state',None)!='ready' or result['overall']['scored_stories']>=MINIMUM_PAIRS:return False
        if any(story['stock_sentiment'].get('scoring_state')=='scoring' for story in result['stories']):return False
        if not self._search_lock.acquire(blocking=False):return False
        try:
            key=search.SOURCE_ID+':'+symbol;now=datetime.now(timezone.utc)
            last=self.store.state(key).get('last_attempt_at_utc')
            if last and now-datetime.fromisoformat(last)<search.RETRY_AFTER:return False
            state={'last_attempt_at_utc':now.isoformat()}
            added=0
            try:
                found=search.search_company(symbol,self.fetcher)
                have={search.headline_key(story['title']) for story in result['stories']}  # keep the publisher feed's own copy
                for source,story in found:
                    if search.headline_key(story['title']) not in have:added+=self.store.save(source,[story])['new_versions']
                state.update(status='retrieved',last_success_at_utc=now.isoformat(),received_items=len(found))
            except Exception as error:
                state.update(status='unavailable',error_kind=type(error).__name__)
            self.store.set_state(key,state)
            self.store.set_state(search.SOURCE_ID,{**state,'last_symbol':symbol})
            return added>0
        finally:self._search_lock.release()

    def stock_brief(self,symbol,refresh=True,remember=True,score_wait=None):
        symbol=resolve_query(symbol)
        if symbol=='ALL':raise ValueError('Choose a stock or index for its news sentiment.')
        brief=self.brief(symbol,refresh=refresh,remember=remember,score_wait=score_wait)
        result=analyse_stock(brief)
        if refresh and self._search_if_thin(symbol,result):
            brief=self.brief(symbol,refresh=False,remember=remember,score_wait=score_wait)
            result=analyse_stock(brief)
        result.update({'model':brief['model'],'sources':brief['sources'],'coverage':brief['coverage'],
                       'query_coverage':brief['query_coverage'],'technical_news_fusion':brief['technical_news_fusion'],
                       'entity_link_policy':brief['entity_link_policy']})
        citations={a['id']:{k:a[k] for k in ['id','title','url','source']} for a in result['explanation']['drivers'][:3]}
        for article in result['morning_brief']['entries']:
            citations.setdefault(article['id'],{k:article[k] for k in ['id','title','url','source']})
        result['briefing']={'citations':list(citations.values())[:10]}
        story_keys=('id','title','url','source_name','published_at_utc','stock_sentiment','weight','contribution',
                    'investor_brief','also_reported_by')
        result['brief_id']=_brief_id({'symbol':symbol,'model_version':brief['model']['model_version'],
            'inference_version':brief['model'].get('inference_version'),
            **{key:result[key] for key in ('policy_version','entity_link_policy','window','overall','evidence_checks',
                                           'investor_brief','morning_brief','briefing')},
            'stories':[{key:story.get(key) for key in story_keys} for story in result['stories']]})
        if remember:self._remember(result,datetime.now(timezone.utc))
        return result

    def explain(self,brief_id,question):
        with self._snapshot_lock:stored=self._snapshots.get(brief_id)
        if not stored or (datetime.now(timezone.utc)-stored[0]).total_seconds()>1200:
            raise LookupError('News briefing expired. Refresh before asking again.')
        return explain_brief(stored[1],question)
