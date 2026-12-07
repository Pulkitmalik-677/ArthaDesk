"""Offline checks only: publisher content never becomes instructions or labels."""
from datetime import datetime,timedelta,timezone
from unittest.mock import Mock

import pytest

from eafhat_fakes import engine as fake_engine,scored

from pattern_intelligence.news import feeds,social
from pattern_intelligence.news.entities import ENTITIES,link_entities,target_context,resolve_query
from pattern_intelligence.news.service import NewsService
from pattern_intelligence.news.sentiment import SentimentEngine
from pattern_intelligence.news.sources import Source,registry
from pattern_intelligence.news.store import NewsStore
from pattern_intelligence.news_contract import NewsEvidence


SOURCE=Source('fixture','Fixture publisher','https://news.example.org/rss',('news.example.org',))


def item(title='Infosys profits rise',url='https://news.example.org/a',published=True):
    return {'title':title,'url':url,'published_at_utc':(datetime.now(timezone.utc)-timedelta(hours=1)).isoformat() if published else None,
            'timestamp_kind':'publisher_reported' if published else 'publication_unknown','publisher_attribution':None}


class FakeSentiment:
    def status(self):return {'model_version':'offline-fixture','trained_model_available':True}
    def analyse(self,title,mention,span=None,entity_name=None):
        return {'label':'positive','score':.7,'model_version':'offline-fixture','method':'test_only','evidence':mention}


@pytest.fixture
def service(tmp_path,monkeypatch):
    monkeypatch.delenv('NEWS_ENABLE_X',raising=False)
    return NewsService(NewsStore(tmp_path/'news.sqlite3'),FakeSentiment(),lambda *args:([],{'http_status':200}))


@pytest.mark.parametrize('url',[
    'http://news.example.org/rss','https://news.example.org.evil.test/x',
    'https://news.example.org@127.0.0.1/a','https://127.0.0.1/',
    'file:///etc/passwd','javascript:alert(1)','https://news.example.org:8080/a',
    'https://user:secret@news.example.org/a',
])
def test_source_url_rejects_unsafe_destinations(url):
    assert feeds.safe_url(url,SOURCE.domains) is None


def test_publisher_link_cleanup_and_bounded_text():
    assert feeds.safe_url('http://news.example.org/a?utm_source=feed&id=2#abc',SOURCE.domains,True)=='https://news.example.org/a?id=2'
    assert feeds.clean_text('<script>steal()</script><b>Infosys</b> &amp; profits')=='Infosys & profits'
    assert len(feeds.clean_text('a'*1000))==320


def test_xml_entities_are_not_expanded():
    xml=b'<!DOCTYPE rss [<!ENTITY xxe SYSTEM "file:///private">]><rss><channel><item><title>&xxe;</title></item></channel></rss>'
    with pytest.raises(Exception):feeds.parse_feed(xml,SOURCE)


def test_rss_and_atom_dates_keep_unknown_distinct():
    rss=b'<rss><channel><item><title><![CDATA[<b>Infosys</b> rises]]></title><link>http://news.example.org/a</link><pubDate>Sat, 24 Oct 2026 09:00:00 +0530</pubDate></item><item><title>Unknown time</title><link>https://news.example.org/b</link></item><item><title>Bad host</title><link>https://evil.test/a</link></item></channel></rss>'
    rows=feeds.parse_feed(rss,SOURCE)
    assert len(rows)==2 and rows[0]['title']=='Infosys rises'
    assert rows[0]['published_at_utc']=='2026-10-24T03:30:00+00:00'
    assert rows[1]['published_at_utc'] is None
    atom=b'<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>A</title><link href="https://news.example.org/c"/><published>2026-10-24T03:30:00Z</published></entry></feed>'
    assert feeds.parse_feed(atom,SOURCE)[0]['published_at_utc']==rows[0]['published_at_utc']
    assert feeds.publication_time('2026-10-24T03:30:00') is None
    with pytest.raises(ValueError):feeds.parse_feed(b'<html/>',SOURCE)


def test_redirect_is_validated_before_second_request(monkeypatch):
    response=Mock(status_code=302,headers={'Location':'https://127.0.0.1/private'})
    response.__enter__=Mock(return_value=response);response.__exit__=Mock(return_value=False)
    session=Mock();session.get.return_value=response
    monkeypatch.setattr(feeds.requests,'Session',lambda:session)
    with pytest.raises(ValueError):feeds.fetch_feed(SOURCE)
    assert session.get.call_count==1
    assert session.get.call_args.kwargs['allow_redirects'] is False
    session.close.assert_called_once()


def test_store_preserves_versions_reversions_and_point_in_time(tmp_path):
    store=NewsStore(tmp_path/'news.sqlite3');now=datetime.now(timezone.utc)-timedelta(minutes=10)
    a=item();a['published_at_utc']=(now-timedelta(hours=1)).isoformat()
    assert store.save(SOURCE,[a],now)['new_versions']==1
    first=store.articles(cutoff=now)[0]
    assert store.save(SOURCE,[a],now+timedelta(minutes=1))['new_versions']==0
    b={**a,'title':'Infosys profits fall'}
    store.save(SOURCE,[b],now+timedelta(minutes=2))
    assert store.articles(cutoff=now+timedelta(minutes=1))[0]['id']==first['id']
    assert store.articles(cutoff=now+timedelta(minutes=3))[0]['title']==b['title']
    store.save(SOURCE,[a],now+timedelta(minutes=4))
    current=store.articles()[0]
    assert current['title']==a['title'] and current['id']!=first['id']
    assert current['first_seen_at_utc']==(now+timedelta(minutes=4)).isoformat()
    with store.connect() as db:assert db.execute('SELECT count(*) FROM articles').fetchone()[0]==3


def test_same_timestamp_edit_returns_one_latest_version(tmp_path):
    store=NewsStore(tmp_path/'news.sqlite3');now=datetime.now(timezone.utc)
    store.save(SOURCE,[item(),item('Infosys edited headline')],now)
    assert len(store.articles())==1
    assert store.articles()[0]['title']=='Infosys edited headline'


def test_future_dates_quarantined_unknown_dates_not_invented(tmp_path):
    store=NewsStore(tmp_path/'news.sqlite3')
    future=item();future['published_at_utc']=(datetime.now(timezone.utc)+timedelta(days=1)).isoformat()
    assert store.save(SOURCE,[future])['future_dated_quarantined']==1
    store.save(SOURCE,[item(published=False)])
    assert store.articles()[0]['published_at_utc'] is None


@pytest.mark.parametrize('text,expected',[
    ('Reliance Power and Reliance Capital rise',set()),
    ('Reliance Communications shares climbed',set()),
    ('Reliance Industries gains',{'RELIANCE.NS'}),
    ('reliance industries reports stronger sales',{'RELIANCE.NS'}),
    ('RIL reports quarterly earnings',{'RELIANCE.NS'}),
    ('Reliance shares rise as margins recover',{'RELIANCE.NS'}),
    ('Reliance on track to meet capex target',{'RELIANCE.NS'}),
    ('NSE ticker reliance.ns gained',{'RELIANCE.NS'}),
    ('Trading update on $reliance',{'RELIANCE.NS'}),
    ('A deepening reliance on external demand leaves China more exposed',set()),
    ('Reliance on exports rises as local demand fades',set()),
    ('A Greater Reliance Upon Exports Leaves China Exposed',set()),
    ('The country’s reliance grows',set()),
    ('SBI Life grows',{'SBILIFE.NS'}),
    ('SBI Cards falls',set()),
    ('Bank Nifty gains',{'^NSEBANK'}),
    ('Nifty IT rises',set()),
    ('Nifty 50 and Bank Nifty fall',{'^NSEI','^NSEBANK'}),
    ('TCS rises while Infosys falls',{'TCS.NS','INFY.NS'}),
])
def test_conservative_company_disambiguation(text,expected):
    assert {row['symbol'] for row in link_entities(text)}==expected


def test_target_context_is_observable_and_entity_specific():
    headline='TCS profits rise while Infosys profit falls'
    first=target_context(headline,'TCS');second=target_context(headline,'Infosys')
    assert first['text']=='TARGET profits rise'
    assert second['text']=='TARGET profit falls'
    assert '[SENT:' not in first['text'] and '[NEUTRAL]' not in first['text']
    assert target_context(headline,'Missing issuer') is None


@pytest.mark.parametrize('query,symbol',[
    ('Infosys','INFY.NS'),('reliance','RELIANCE.NS'),('tcs','TCS.NS'),
    ('HDFC Bank','HDFCBANK.NS'),('SBI Life','SBILIFE.NS'),('SBI','SBIN.NS'),
    ('Nifty 50','^NSEI'),('Bank Nifty','^NSEBANK'),('','ALL'),('DIXON.NS','DIXON.NS'),
])
def test_company_query_lookup_is_separate_from_headline_ner(query,symbol):
    assert resolve_query(query)==symbol


def test_missing_model_files_show_no_sentiment_and_no_fallback(tmp_path):
    engine=SentimentEngine(cache_db=tmp_path/'s.sqlite3',checkpoint=tmp_path/'none.pt',encoder_dir=tmp_path/'none')
    status=engine.status()
    assert not status['trained_model_available'] and status['state']=='not_available'
    assert 'Model not available' in status['note'] and status['model_version'] is None
    result=engine.analyse('Infosys rises','Infosys')
    assert result['label']=='unavailable' and result['score'] is None and result['scoring_state']=='not_available'


def test_corrupt_checkpoint_reports_an_error_and_shows_no_sentiment(tmp_path):
    encoder=tmp_path/'enc';encoder.mkdir();(encoder/'spm.model').write_bytes(b'x');(encoder/'config.json').write_text('{}')
    checkpoint=tmp_path/'bad.pt';checkpoint.write_bytes(b'invalid local artifact')
    engine=SentimentEngine(cache_db=tmp_path/'s.sqlite3',checkpoint=checkpoint,encoder_dir=encoder)
    engine.warm_up();engine._thread.join(60)
    assert engine.state=='error' and engine.status()['load_error']
    assert engine.analyse('Infosys rises','Infosys')['label']=='unavailable'


def test_local_model_scores_are_not_price_probabilities(tmp_path):
    engine,_=fake_engine(tmp_path);result=scored(engine,'Infosys rises','Infosys',name='Infosys')
    assert result['label']=='positive' and result['score']==.6
    assert result['forecast_probability'] is None
    assert result['score_kind']=='uncalibrated_sentiment_not_price'
    assert engine.status()['eaf_hat_available'] is True and result['method']=='eaf_hat'
    assert engine.status()['model_version']=='sha256:'+'ab'*32


def test_brief_deduplicates_tone_not_truth_and_honours_scope(service):
    service.store.save(SOURCE,[item()])
    other=Source('other','Another feed','https://news.example.org/b',SOURCE.domains)
    service.store.save(other,[item(url='https://news.example.org/b')])
    service.store.save(SOURCE,[item('TCS profit falls',url='https://news.example.org/c')])
    brief=service.brief('INFY.NS',refresh=False)
    assert len(brief['articles'])==2 and brief['coverage']['unique_headline_clusters']==1
    assert brief['watch'][0]['headlines']==1
    assert brief['watch'][0]['source_count']==2  # Coverage survives deduplication, without a second tone vote.
    assert brief['watch'][0]['forecast_probability'] is None
    assert brief['technical_news_fusion']['status']=='not_enabled'
    evidence=NewsEvidence(**brief['articles'][0]['entities'][0]['point_in_time_evidence'])
    assert evidence.usable_at(datetime.now(timezone.utc))
    assert not evidence.usable_at(evidence.first_seen_at_utc-timedelta(seconds=1))
    answer=service.explain(brief['brief_id'],'Summarize')
    assert {c['id'] for c in answer['citations']}<={a['id'] for a in brief['articles']}
    assert answer['symbol']=='INFY.NS'
    assert service.explain(brief['brief_id'],'Should I buy?')['forecast_probability'] is None
    with pytest.raises(ValueError):service.brief('https://evil.test',refresh=False)


def test_unsupported_symbol_is_not_misrepresented_as_supported_with_no_news(service):
    brief=service.brief('DIXON.NS',refresh=False)
    assert not brief['query_coverage']['supported'] and not brief['articles']
    assert 'not yet' in brief['query_coverage']['message']
    assert len(brief['supported_symbols'])==len(ENTITIES)
    service.store.save(SOURCE,[item()])
    assert service.brief('Infosys',refresh=False)['symbol']=='INFY.NS'


def test_model_version_is_the_checkpoint_hash_and_changes_with_it(tmp_path):
    first,_=fake_engine(tmp_path/'a');second,_=fake_engine(tmp_path/'b');other,_=fake_engine(tmp_path/'c',sha='cd'*32)
    assert first.status()['model_version']==second.status()['model_version']
    assert first.status()['model_version']!=other.status()['model_version']
    assert first.status()['inference_version']!=other.status()['inference_version']


def test_unknown_publication_has_no_aggregated_tone(service):
    service.store.save(SOURCE,[item(published=False)])
    brief=service.brief(refresh=False)
    assert len(brief['articles'])==1 and not brief['watch']
    assert brief['articles'][0]['eligible_for_tone'] is False
    assert brief['articles'][0]['entities'][0]['point_in_time_evidence'] is None


def test_undated_notice_cannot_outrank_published_news_by_fetch_time(service):
    service.store.save(SOURCE,[item('Undated appeal notice',published=False),item() | {'url':'https://news.example.org/b'}])
    brief=service.brief(refresh=False)
    assert brief['articles'][0]['title']=='Infosys profits rise'
    assert brief['briefing']['citations'][0]['title']=='Infosys profits rise'


def test_failed_source_keeps_saved_evidence_without_secret_errors(service,monkeypatch):
    monkeypatch.setattr('pattern_intelligence.news.service.registry',lambda:[SOURCE])
    service.store.save(SOURCE,[item()])
    service.fetcher=Mock(side_effect=RuntimeError('Bearer SECRET must not leak'))
    brief=service.brief()
    assert brief['articles'][0]['source_status']=='unavailable'
    assert brief['coverage']['source_feeds_available']==0
    assert 'SECRET' not in str(brief)
    service.refresh();assert service.fetcher.call_count==1  # bounded retry window


@pytest.mark.parametrize('kind,expected,recent',[
    ('fresh','recent_dated_items',1),('old','stale_dated_items',0),('undated','undated_items_only',0),
])
def test_transport_success_does_not_imply_content_freshness(service,monkeypatch,kind,expected,recent):
    monkeypatch.setattr('pattern_intelligence.news.service.registry',lambda:[SOURCE])
    article=item(published=kind!='undated')
    if kind=='old':article['published_at_utc']='2016-10-05T09:29:14+00:00'
    service.store.save(SOURCE,[article]);service.store.set_state(SOURCE.id,{'status':'retrieved'})
    brief=service.brief(refresh=False)
    assert brief['sources'][0]['status']=='retrieved'
    assert brief['sources'][0]['content_freshness']['status']==expected
    assert brief['coverage']['source_feeds_available']==1
    assert brief['coverage']['source_feeds_with_recent_dated_items']==recent
    if kind=='old':assert not brief['articles']


def test_x_disabled_never_makes_paid_requests(service,monkeypatch):
    monkeypatch.setattr('pattern_intelligence.news.service.registry',lambda:[])
    fetch=Mock(side_effect=AssertionError('Unexpected X request'))
    monkeypatch.setattr(social,'fetch_posts',fetch)
    service.refresh();fetch.assert_not_called()
    assert social.status()['enabled'] is False
    assert all(not source.enabled for source in registry() if source.id in {'reuters','ap','bloomberg','economic_times'})


def test_offline_preview_cannot_contact_feeds_or_x(service,monkeypatch):
    service.network_enabled=False
    service.fetcher=Mock(side_effect=AssertionError('Offline mode must never fetch'))
    monkeypatch.setattr(social,'fetch_posts',Mock(side_effect=AssertionError('Offline mode must never use X')))
    service.store.save(SOURCE,[item()])
    result=service.brief()
    assert result['refresh']['status']=='offline_saved_only'
    assert result['coverage']['source_feeds_available']==0
    assert result['articles'] and all(not source['enabled'] for source in result['sources'])
    service.fetcher.assert_not_called();social.fetch_posts.assert_not_called()


def test_x_legacy_controls_do_not_imply_review_or_spending_approval(monkeypatch):
    monkeypatch.setenv('NEWS_ENABLE_X','1');monkeypatch.setenv('X_BEARER_TOKEN','private-fixture')
    monkeypatch.setenv('X_ALLOWED_ACCOUNTS','bad/handle')
    assert not social.status()['enabled']
    monkeypatch.setenv('X_ALLOWED_ACCOUNTS','reviewed_handle')
    monkeypatch.delenv('X_API_SPEND_APPROVED',raising=False)
    monkeypatch.delenv('X_REVIEWED_ACCOUNTS_FILE',raising=False)
    status=social.status()
    assert not status['enabled'] and 'private-fixture' not in str(status)
    assert {'spend_approved','review_manifest_valid'}<=set(status['missing_controls'])


def test_expired_or_unknown_brief_has_no_fabricated_answer(service):
    brief=service.brief(refresh=False)
    created,payload=service._snapshots[brief['brief_id']]
    service._snapshots[brief['brief_id']]=(created-timedelta(minutes=21),payload)
    with pytest.raises(LookupError):service.explain(brief['brief_id'],'Explain')
    with pytest.raises(LookupError):service.explain('0'*24,'Explain')


def test_api_handlers_reject_missing_snapshot_and_invalid_scope(service,monkeypatch):
    from fastapi import HTTPException
    from pattern_intelligence import api
    monkeypatch.setattr(api,'news_service',service)
    # Direct handlers: HTTP and origin boundaries are also exercised by live check.
    assert api.news_brief('ALL')['brand']=='ArthaDesk'
    with pytest.raises(HTTPException) as error:api.news_brief('AAPL')
    assert error.value.status_code==400
    with pytest.raises(HTTPException) as error:api.news_explain(api.NewsQuestion(brief_id='0'*24,question='Explain'))
    assert error.value.status_code==409
    assert not api.news_sources()['claims_independently_verified']
