"""Mock-only X tests: never make a billable provider request."""
from datetime import datetime,timedelta,timezone
import json
from unittest.mock import Mock

import pytest
import requests

from pattern_intelligence.news import social
from pattern_intelligence.news.entities import ENTITIES
from pattern_intelligence.news.service import NewsService
from pattern_intelligence.news.store import NewsStore


@pytest.fixture
def config(tmp_path,monkeypatch):
    now=datetime.now(timezone.utc)
    account={'handle':'reviewed_source','user_id':'12345678',
             'identity_source_url':'https://publisher.example/about/social',
             'reviewed_at_utc':(now-timedelta(days=1)).isoformat()}
    path=tmp_path/'accounts.json'
    path.write_text(json.dumps({'accounts':[account]}),encoding='utf-8')
    for name,value in {'NEWS_ENABLE_X':'1','X_BEARER_TOKEN':'fixture-secret-never-live',
                       'X_ALLOWED_ACCOUNTS':'reviewed_source','X_API_SPEND_APPROVED':'1',
                       'X_REVIEWED_ACCOUNTS_FILE':str(path),'X_MAX_PAGES':'1','X_MAX_RESULTS_PER_PAGE':'20'}.items():
        monkeypatch.setenv(name,value)
    return now,path,account


def post(now,text='Infosys reported revenue growth.',post_id='987654321',author_id='12345678'):
    return {'id':post_id,'text':text,'author_id':author_id,
            'created_at':(now-timedelta(hours=1)).isoformat()}


def response(posts,token=None,users=None,**extra):
    result=Mock(status_code=200,headers={})
    result.json.return_value={'data':posts,'includes':{'users':users or [
        {'id':'12345678','username':'reviewed_source','verified':True,'verified_type':'blue'}]},
        'meta':{'next_token':token} if token else {},**extra}
    return result


def test_configuration_has_no_secret_and_all_five_controls_are_required(config,monkeypatch):
    status=social.status()
    assert status['enabled'] and all(status['controls'].values())
    assert 'fixture-secret' not in json.dumps(status)
    assert status['supported_symbol_count']==len(ENTITIES) and status['badges_are_not_fact_checks']
    for variable,control in [('NEWS_ENABLE_X','opt_in'),('X_BEARER_TOKEN','token_configured'),
                             ('X_API_SPEND_APPROVED','spend_approved'),
                             ('X_ALLOWED_ACCOUNTS','allowlist_valid'),('X_REVIEWED_ACCOUNTS_FILE','review_manifest_valid')]:
        with monkeypatch.context() as ctx:
            ctx.delenv(variable,raising=False)
            ctx.setattr(social.requests,'Session',Mock(side_effect=AssertionError('Must not call X')))
            assert not social.status()['enabled'] and control in social.status()['missing_controls']
            assert social.fetch_scoped_posts('INFY.NS')[1]['requests_made']==0


@pytest.mark.parametrize('changes',[
    {'handle':'other_source'},{'user_id':'not-a-number'},{'identity_source_url':'http://publisher.example'},
    {'identity_source_url':'https://user:secret@publisher.example'},
    {'reviewed_at_utc':'2099-01-01T00:00:00Z'},{'reviewed_at_utc':'2026-10-01'},
])
def test_invalid_review_manifest_fails_closed(config,changes):
    _,path,account=config
    path.write_text(json.dumps({'accounts':[{**account,**changes}]}),encoding='utf-8')
    assert not social.status()['enabled'] and not social.reviewed_accounts()


def test_stock_queries_use_registry_aliases_not_client_operators(config):
    for symbol in ENTITIES:
        query=social.build_query(symbol)
        assert len(query)<=512 and 'from:reviewed_source' in query and '-is:retweet' in query
        assert '"'+ENTITIES[symbol][0]+'"' in query
    for bad in ('INFY.NS OR from:evil','https://example.com','ALL','UNMAPPED.NS'):
        with pytest.raises(ValueError):social.build_query(bad)
        rows,meta=social.fetch_scoped_posts(bad)
        assert not rows and not meta['supported'] and meta['requests_made']==0


def test_only_pinned_author_identity_and_target_issuer_are_accepted(config):
    now,_,_=config;session=Mock()
    session.get.return_value=response([
        post(now),post(now,post_id='2',author_id='999'),
        post(now,text='TCS reported profits.',post_id='3'),
        post(now,post_id='4',author_id='888')],users=[
            {'id':'12345678','username':'reviewed_source','verified_type':'blue'},
            {'id':'999','username':'reviewed_source','verified_type':'government'},
            {'id':'888','username':'impostor','verified_type':'business'}])
    rows,meta=social.fetch_scoped_posts('INFY.NS',session=session,now=now)
    assert [r['url'] for r in rows]==['https://x.com/reviewed_source/status/987654321']
    assert rows[0]['author_id']=='12345678' and meta['rejected_posts']==3
    assert rows[0]['identity_review']['independently_verified'] is False
    assert rows[0]['feed_excerpt']=='Infosys reported revenue growth.'
    assert session.get.call_args.kwargs['allow_redirects'] is False
    params=session.get.call_args.kwargs['params']
    assert params['post.fields']=='created_at,text,note_post'
    assert params['expansions']=='author_id'
    assert 'tweet.fields' not in params


def test_badge_is_not_a_requirement_or_truth_claim(config):
    now,_,_=config;session=Mock()
    session.get.return_value=response([post(now)],users=[{'id':'12345678','username':'reviewed_source','verified':False}])
    rows,_=social.fetch_scoped_posts('INFY.NS',session=session,now=now)
    assert rows and rows[0]['platform_verified'] is False
    assert 'not independently fact-checked' in rows[0]['verification_note']


def test_sbi_life_does_not_become_a_state_bank_post(config):
    now,_,_=config;session=Mock();session.get.return_value=response([post(now,'SBI Life reported profits.')])
    rows,meta=social.fetch_scoped_posts('SBIN.NS',session=session,now=now)
    assert not rows and meta['rejected_posts']==1


def test_pagination_is_bounded_and_deduplicates_posts(config,monkeypatch):
    now,_,_=config;monkeypatch.setenv('X_MAX_PAGES','2');session=Mock()
    session.get.side_effect=[response([post(now)],token='next-page'),
                             response([post(now),post(now,post_id='2')],token='more-pages')]
    rows,meta=social.fetch_scoped_posts('INFY.NS',session=session,now=now)
    assert len(rows)==2 and session.get.call_count==2 and meta['pagination_truncated']
    assert session.get.call_args_list[1].kwargs['params']['next_token']=='next-page'
    assert not meta['coverage_complete'] and meta['requests_made']==2


def test_repeated_cursor_stops_pagination(config,monkeypatch):
    now,_,_=config;monkeypatch.setenv('X_MAX_PAGES','3');session=Mock()
    session.get.return_value=response([post(now)],token='same')
    with pytest.raises(social.XFetchError,match='invalid_pagination'):
        social.fetch_scoped_posts('INFY.NS',session=session,now=now)
    assert session.get.call_count==2


@pytest.mark.parametrize('http,kind',[(401,'credentials_rejected'),(402,'billing_or_quota_required'),
                                    (403,'entitlement_required'),(429,'rate_limited'),(503,'provider_unavailable'),(302,'request_rejected')])
def test_failures_are_safe_and_retries_bounded(config,http,kind):
    now,_,_=config;session=Mock();session.get.return_value=Mock(status_code=http,headers={'Retry-After':'1800'},text='fixture-secret')
    with pytest.raises(social.XFetchError) as caught:
        social.fetch_scoped_posts('INFY.NS',session=session,now=now)
    assert caught.value.kind==kind and caught.value.retry_after_seconds>=900
    assert 'fixture-secret' not in str(caught.value)


def test_missing_future_old_and_reply_dates_are_not_scored(config):
    now,_,_=config;session=Mock()
    session.get.return_value=response([post(now),{**post(now,post_id='2'),'created_at':None},
        {**post(now,post_id='3'),'created_at':(now+timedelta(minutes=1)).isoformat()},
        {**post(now,post_id='4'),'created_at':(now-timedelta(days=8)).isoformat()},
        {**post(now,post_id='5'),'referenced_posts':[{'type':'replied_to','id':'11'}]}])
    rows,meta=social.fetch_scoped_posts('INFY.NS',session=session,now=now)
    assert len(rows)==1 and meta['rejected_posts']==4


def test_refresh_cooldown_is_scoped_and_background_does_not_search(config,tmp_path,monkeypatch):
    now,_,_=config;monkeypatch.setattr('pattern_intelligence.news.service.registry',lambda:[])
    fetch=Mock(return_value=([],{'status':'retrieved','requests_made':1,'pagination_truncated':False}))
    monkeypatch.setattr(social,'fetch_scoped_posts',fetch)
    service=NewsService(store=NewsStore(tmp_path/'news.sqlite3'),sentiment=Mock())
    service.refresh();fetch.assert_not_called()
    service.refresh('INFY.NS');service.refresh('INFY.NS')
    assert fetch.call_count==1
    assert service.refresh('TCS.NS')['x']['status']=='waiting_for_search_slot'
    assert service._x_coverage('TCS.NS')['status']=='waiting_for_search_slot'
    assert fetch.call_count==1
    state=service.store.state('x');state['last_attempt_at_utc']=(now-timedelta(seconds=61)).isoformat();service.store.set_state('x',state)
    service.refresh('TCS.NS');assert fetch.call_count==2
    assert service._x_coverage('INFY.NS')['last_success_at_utc']


def test_rate_limit_failure_is_cached_without_leaking_exception(config,tmp_path,monkeypatch):
    monkeypatch.setattr('pattern_intelligence.news.service.registry',lambda:[])
    fetch=Mock(side_effect=social.XFetchError('rate_limited',1800));monkeypatch.setattr(social,'fetch_scoped_posts',fetch)
    service=NewsService(store=NewsStore(tmp_path/'news.sqlite3'),sentiment=Mock())
    one=service.refresh('INFY.NS')['x'];two=service.refresh('INFY.NS')['x']
    assert one['status']==two['status']=='rate_limited' and fetch.call_count==1
    assert 'last_success_at_utc' not in one and 'fixture-secret' not in str(one)
    cross_stock=service.refresh('TCS.NS')['x']
    assert cross_stock['status']=='rate_limited' and cross_stock['shared_source_backoff']
    assert service._x_coverage('TCS.NS')['status']=='rate_limited'
    assert service._x_coverage('TCS.NS')['shared_source_backoff']
    assert fetch.call_count==1


def test_saved_content_has_stable_identity_and_revoked_authors_cannot_vote(config,tmp_path):
    now,path,account=config;session=Mock();session.get.return_value=response([post(now)])
    rows,_=social.fetch_scoped_posts('INFY.NS',session=session,now=now)
    from pattern_intelligence.news.sources import Source
    store=NewsStore(tmp_path/'news.sqlite3');source=Source('x','X','https://api.x.com',('x.com',),'social_post')
    store.save(source,rows,now=now);saved=store.articles()[0]
    assert social.accept_stored_post(saved)
    store.save(source,rows,now=now+timedelta(minutes=1));again=store.articles()[0]
    assert saved['id']==again['id'] and saved['first_seen_at_utc']==again['first_seen_at_utc']
    path.write_text(json.dumps({'accounts':[{**account,'user_id':'999'}]}),encoding='utf-8')
    assert not social.accept_stored_post(saved)


def test_connection_exception_body_is_not_exposed(config):
    now,_,_=config;session=Mock();session.get.side_effect=requests.RequestException('Bearer fixture-secret')
    with pytest.raises(social.XFetchError) as caught:social.fetch_scoped_posts('INFY.NS',session=session,now=now)
    assert str(caught.value)=='X search could not complete: connection_unavailable'


def test_documented_long_post_and_reference_response_names(config):
    now,_,_=config;session=Mock()
    session.get.return_value=response([
        {**post(now,'Short excerpt'),'note_post':{'text':'Infosys reported a new contract.'}},
        {**post(now,post_id='2'),'referenced_posts':[{'type':'retweeted','id':'10'}]},
        {**post(now,post_id='3'),'in_reply_to_user_id':'1234'}])
    rows,meta=social.fetch_scoped_posts('INFY.NS',session=session,now=now)
    assert [r['feed_excerpt'] for r in rows]==['Infosys reported a new contract.']
    assert meta['rejected_posts']==2


def test_malformed_post_fields_and_ambiguous_authors_are_rejected(config):
    now,_,_=config;session=Mock()
    session.get.return_value=response([
        {**post(now),'text':['Infosys','not a text field']},
        {**post(now,post_id='2'),'created_at':{'not':'a timestamp'}},
        {**post(now,post_id='3'),'referenced_posts':{'type':'replied_to'}},
        post(now,post_id='4')])
    rows,meta=social.fetch_scoped_posts('INFY.NS',session=session,now=now)
    assert len(rows)==1 and meta['rejected_posts']==3
    session.get.return_value=response([post(now)],users=[
        {'id':'12345678','username':'reviewed_source'},{'id':'12345678','username':'impostor'}])
    rows,meta=social.fetch_scoped_posts('INFY.NS',session=session,now=now)
    assert not rows and meta['rejected_posts']==1
