"""Official X search using operator-reviewed account identities and bounded cost.

No scraper, badge-as-truth rule, automatic account lookup or implicit spending.
References: docs.x.com/x-api/posts/search-recent-posts and
docs.x.com/x-api/getting-started/pricing (reviewed 30 October 2026).
"""
from datetime import datetime,timedelta,timezone
import hashlib
import json
import os
from pathlib import Path
import re
from urllib.parse import urlsplit

import requests

from .entities import ENTITIES,link_entities,resolve_query
from .feeds import clean_text,publication_time
from ..settings import PROJECT_ROOT

ENDPOINT='https://api.x.com/2/tweets/search/recent'
POLL_SECONDS=900
HANDLE=re.compile(r'[A-Za-z0-9_]{1,15}')
NUMERIC_ID=re.compile(r'[0-9]{1,25}')


class XFetchError(RuntimeError):
    """Only safe classifications may reach status storage."""
    def __init__(self,kind,retry_after_seconds=POLL_SECONDS):
        super().__init__('X search could not complete: '+kind)
        self.kind=kind
        self.retry_after_seconds=min(86400,max(POLL_SECONDS,int(retry_after_seconds)))


def _integer(name,default,minimum,maximum):
    try:return min(maximum,max(minimum,int(os.getenv(name,str(default)))))
    except (ValueError,TypeError):return default


def _accounts():
    handles=[h.strip().lower() for h in os.getenv('X_ALLOWED_ACCOUNTS','').split(',') if h.strip()]
    valid=bool(handles) and len(handles)<=10 and len(set(handles))==len(handles) and all(HANDLE.fullmatch(h) for h in handles)
    return (handles,True) if valid else ([],False)


def reviewed_accounts(now=None):
    """Read public identity evidence, never bearer tokens or fetch URLs.

    The app validates the operator's manifest structure and pins IDs; it does
    not claim to have independently verified ownership or a post's truth.
    """
    handles,valid=_accounts()
    path=os.getenv('X_REVIEWED_ACCOUNTS_FILE','').strip()
    if not valid or not path:return []
    now=now or datetime.now(timezone.utc)
    try:
        path=Path(path)
        if not path.is_absolute():path=PROJECT_ROOT/path
        if not path.is_file() or path.stat().st_size>65536:return []
        payload=json.loads(path.read_text(encoding='utf-8-sig'))
        rows=payload.get('accounts') if isinstance(payload,dict) else None
        if not isinstance(rows,list) or len(rows)!=len(handles):return []
        result=[];seen_ids=set();seen_handles=set()
        for row in rows:
            if not isinstance(row,dict):return []
            handle=str(row.get('handle','')).lower();user_id=str(row.get('user_id',''))
            url=str(row.get('identity_source_url',''));date=publication_time(row.get('reviewed_at_utc'))
            parsed=urlsplit(url)
            if (not HANDLE.fullmatch(handle) or handle not in handles or handle in seen_handles
                or not NUMERIC_ID.fullmatch(user_id) or user_id in seen_ids
                or parsed.scheme!='https' or not parsed.hostname or parsed.username or parsed.password
                or parsed.port not in {None,443} or not date
                or datetime.fromisoformat(date)>now+timedelta(minutes=5)):
                return []
            result.append({'handle':handle,'user_id':user_id,'identity_source_url':url,'reviewed_at_utc':date})
            seen_handles.add(handle);seen_ids.add(user_id)
        return sorted(result,key=lambda a:a['handle'])
    except (OSError,ValueError,TypeError,AttributeError):return []


def status():
    handles,valid=_accounts();accounts=reviewed_accounts()
    controls={'opt_in':os.getenv('NEWS_ENABLE_X')=='1',
              'token_configured':bool(os.getenv('X_BEARER_TOKEN','').strip()),
              'spend_approved':os.getenv('X_API_SPEND_APPROVED')=='1',
              'allowlist_valid':valid,'review_manifest_valid':bool(accounts)}
    missing=[key for key,value in controls.items() if not value]
    return {'id':'x','name':'X · Reviewed source accounts','kind':'social_post',
            'enabled':not missing,'status':'configured' if not missing else 'setup_required',
            'controls':controls,'missing_controls':missing,'reviewed_accounts':accounts,
            'accounts_configured':len(handles) if valid else 0,
            'supported_symbol_count':len(ENTITIES),'coverage_scope':'selected_supported_symbol',
            'language_filter':'en',
            'badges_are_not_fact_checks':True,'minimum_refresh_seconds':POLL_SECONDS,
            'max_pages':_integer('X_MAX_PAGES',1,1,3),
            'max_results_per_page':_integer('X_MAX_RESULTS_PER_PAGE',20,10,50),
            'url':'https://docs.x.com/x-api/posts/search-recent-posts',
            'reason':'Requires API access, explicit spending approval and locally reviewed numeric account identities. Searches the selected supported stock only. A badge is not factual verification.'}


def build_query(symbol,accounts=None):
    """Only application-owned aliases and reviewed handles enter operators."""
    symbol=resolve_query(symbol)
    if symbol not in ENTITIES:raise ValueError('Choose a supported stock or index for X search.')
    accounts=reviewed_accounts() if accounts is None else accounts
    handles=[a['handle'] for a in accounts]
    if not handles or len(handles)>10 or any(not HANDLE.fullmatch(h) for h in handles):
        raise ValueError('Reviewed account handles are required.')
    name,aliases=ENTITIES[symbol]
    terms=list(dict.fromkeys((name,*aliases)))[:4]
    terms=[re.sub(r"[^A-Za-z0-9 &.'-]+",' ',term).strip() for term in terms]
    authors='('+' OR '.join('from:'+h for h in handles)+')'
    while terms:
        query=authors+' ('+' OR '.join('"'+term+'"' for term in terms)+') -is:retweet -is:reply lang:en'
        if len(query)<=512:return query
        terms.pop()
    raise ValueError('X query exceeds the conservative self-serve bound.')


def _review_for(author_id,username,accounts):
    if not isinstance(username,str):return None
    return next((a for a in accounts if a['user_id']==str(author_id) and a['handle']==username.lower()),None)


def accept_stored_post(article,accounts=None):
    """Old unreviewed posts and revoked identities cannot contribute."""
    review=_review_for(article.get('author_id'),article.get('author_handle'),reviewed_accounts() if accounts is None else accounts)
    return bool(review and article.get('identity_review',{}).get('user_id')==review['user_id'])


def _retry_seconds(response):
    try:
        reset=float(response.headers.get('x-rate-limit-reset',0))-datetime.now(timezone.utc).timestamp()
        retry=float(response.headers.get('Retry-After',0))
        return min(86400,max(POLL_SECONDS,int(max(reset,retry))))
    except (TypeError,ValueError,OverflowError):return POLL_SECONDS


def fetch_scoped_posts(symbol,*,session=None,now=None):
    """Rows plus retrieval evidence. A bounded search is never complete coverage."""
    config=status();symbol=resolve_query(symbol)
    if symbol not in ENTITIES:
        return [],{'status':'unsupported_symbol','supported':False,'requests_made':0,'coverage_complete':False}
    if not config['enabled']:
        return [],{'status':'setup_required','supported':True,'requests_made':0,
                   'missing_controls':config['missing_controls'],'coverage_complete':False}
    accounts=config['reviewed_accounts'];query=build_query(symbol,accounts)
    now=(now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    start=now-timedelta(days=7)+timedelta(seconds=30)
    params={'query':query,'max_results':config['max_results_per_page'],
            'start_time':start.isoformat().replace('+00:00','Z'),
            'end_time':(now-timedelta(seconds=10)).isoformat().replace('+00:00','Z'),
            # The current API schema selects post.fields. author_id is supplied
            # by its expansion; old tweet field names are not valid selections.
            'sort_order':'recency','post.fields':'created_at,text,note_post',
            'expansions':'author_id','user.fields':'username,verified,verified_type'}
    own=session is None;session=session or requests.Session();session.trust_env=False
    rows=[];seen=set();tokens=set();cursor=None;requests_made=0;rejected=0;partial=False;truncated=False
    try:
        for page in range(config['max_pages']):
            if cursor:params['next_token']=cursor
            try:
                response=session.get(ENDPOINT,timeout=(4,10),allow_redirects=False,
                    headers={'Authorization':'Bearer '+os.environ['X_BEARER_TOKEN']},params=dict(params))
            except requests.RequestException as exc:raise XFetchError('connection_unavailable') from exc
            requests_made+=1
            if response.status_code!=200:
                kind={401:'credentials_rejected',402:'billing_or_quota_required',403:'entitlement_required',
                      429:'rate_limited'}.get(response.status_code,'provider_unavailable' if response.status_code>=500 else 'request_rejected')
                raise XFetchError(kind,_retry_seconds(response))
            try:payload=response.json()
            except (ValueError,TypeError) as exc:raise XFetchError('invalid_response') from exc
            if not isinstance(payload,dict) or not isinstance(payload.get('data',[]),list):raise XFetchError('invalid_response')
            users=payload.get('includes',{}).get('users',[]) if isinstance(payload.get('includes',{}),dict) else []
            if not isinstance(users,list):raise XFetchError('invalid_response')
            authors={}
            for user in users:
                if not isinstance(user,dict):continue
                user_id=str(user.get('id'))
                authors[user_id]=user if user_id not in authors else None
            partial=partial or bool(payload.get('errors'))
            for post in payload.get('data',[])[:config['max_results_per_page']]:
                if not isinstance(post,dict):rejected+=1;continue
                author=authors.get(str(post.get('author_id'))) or {}
                review=_review_for(post.get('author_id'),author.get('username',''),accounts)
                note=post.get('note_post');raw_text=note.get('text') if isinstance(note,dict) and isinstance(note.get('text'),str) else post.get('text')
                text=clean_text(raw_text,3000) if isinstance(raw_text,str) else ''
                post_id=str(post.get('id',''))
                date=post.get('created_at')
                published=publication_time(date) if isinstance(date,str) else None
                mentions=link_entities(text,limit=len(ENTITIES))
                # Parse the documented current response name, keeping a legacy
                # read fallback without requesting deprecated API fields.
                references=post.get('referenced_posts',post.get('referenced_tweets',[]))
                if (not review or not NUMERIC_ID.fullmatch(post_id) or not published
                    or not start<=datetime.fromisoformat(published)<=now
                    or not any(e['symbol']==symbol for e in mentions)
                    or not isinstance(references,list) or post.get('in_reply_to_user_id')
                    or isinstance(references,list) and any(isinstance(r,dict) and r.get('type') in {'retweeted','replied_to'} for r in references)):
                    rejected+=1;continue
                if post_id in seen:continue
                seen.add(post_id)
                rows.append({'title':text[:320],'feed_excerpt':text,'url':'https://x.com/'+review['handle']+'/status/'+post_id,
                    'published_at_utc':published,'timestamp_kind':'platform_reported',
                    'publisher_attribution':review['handle'],'author_id':review['user_id'],'author_handle':review['handle'],
                    'platform_badge':author.get('verified_type') if isinstance(author.get('verified_type'),str) else None,
                    'platform_verified':author.get('verified') if isinstance(author.get('verified'),bool) else None,
                    'identity_review':{**review,'method':'operator_reviewed_id_and_handle','independently_verified':False},
                    'matched_symbols':[e['symbol'] for e in mentions],
                    'verification_note':'Author ID and handle matched the operator-reviewed allowlist. The post claim is not independently fact-checked.'})
            meta=payload.get('meta',{})
            if not isinstance(meta,dict):raise XFetchError('invalid_response')
            cursor=meta.get('next_token')
            if cursor is None:break
            if not isinstance(cursor,str) or not cursor or len(cursor)>2048 or cursor in tokens:raise XFetchError('invalid_pagination')
            tokens.add(cursor);truncated=page+1>=config['max_pages']
        return rows,{'status':'partial_response' if partial else 'retrieved','supported':True,'symbol':symbol,
                     'requests_made':requests_made,'accepted_posts':len(rows),'rejected_posts':rejected,
                     'query_sha256':hashlib.sha256(query.encode()).hexdigest(),
                     'queried_hours':168,'pagination_truncated':truncated,'partial_errors':partial,
                     'coverage_complete':False,'identity_policy':'reviewed_numeric_id_and_handle',
                     'note':'Bounded selected-stock search; an empty result does not establish absence of posts. Text sentiment is not a price forecast.'}
    finally:
        if own:session.close()


def fetch_posts(symbol=None):
    """Compatibility: an unscoped call cannot trigger a paid request."""
    return fetch_scoped_posts(symbol)[0]
