from datetime import datetime,timedelta,timezone
import math
from unittest.mock import Mock

import pandas as pd
import pytest

from pattern_intelligence.news.stock import analyse_stock,summarize_story
from pattern_intelligence.news.service import NewsService
from pattern_intelligence.news.store import NewsStore
from pattern_intelligence.news.sources import Source
from pattern_intelligence.market_board import MarketBoard
from pattern_intelligence.market_data import MarketDataResult

NOW=datetime(2026,10,25,6,tzinfo=timezone.utc)


def story(identifier,age,score=.6,label='positive',symbol='INFY.NS',cluster=None):
    return {'id':identifier,'title':f'Infosys report {identifier}','url':'https://example.com/'+identifier,
        'source_name':'Fixture','published_at_utc':(NOW-timedelta(hours=age)).isoformat() if age is not None else None,
        'first_seen_at_utc':NOW.isoformat(),'cluster_id':cluster or identifier,
        'entities':[{'symbol':symbol,'sentiment':{'label':label,'score':score,'class_scores':{'positive':.7,'negative':.1,'neutral':.2}}}]}


def analyse(rows):return analyse_stock({'symbol':'INFY.NS','articles':rows},NOW)


def test_stock_starts_at_24h_and_does_not_mix_in_older_good_news():
    result=analyse([story('new',2,-.7,'negative'),story('older',30,.9)])
    assert result['window']['used_hours']==24 and not result['window']['expanded']
    assert len(result['stories'])==1 and result['overall']['label']=='bearish'


@pytest.mark.parametrize('age,window',[(24,24),(25,48),(49,72),(73,168),(168,168)])
def test_expansion_only_when_24h_has_no_dated_news(age,window):
    result=analyse([story('one',age)])
    assert result['window']['used_hours']==window
    assert result['window']['expanded']==(window!=24)
    assert result['overall']['evidence_quality']=='limited_sample'


def test_no_evidence_is_not_neutral_and_future_unknown_stale_cannot_vote():
    result=analyse([story('unknown',None),story('future',-2),story('old',200)])
    assert result['overall']['label']=='unavailable' and result['overall']['score'] is None
    assert result['window']['undated_excluded']==1 and not result['stories']


def test_exact_additive_xai_reconstructs_stock_score_and_recency_matters():
    result=analyse([story('recent',1,.8),story('old',13,-.8,'negative')])
    first,second=result['explanation']['drivers']
    assert first['recency_weight']==pytest.approx(2/3)
    assert second['recency_weight']==pytest.approx(1/3)
    assert sum(d['contribution'] for d in result['explanation']['drivers'])==pytest.approx(result['overall']['score'])
    assert result['overall']['score']==pytest.approx(.8/3)
    assert result['overall']['forecast_probability'] is None


def test_duplicate_headlines_are_not_extra_sentiment_votes():
    result=analyse([story('a',1,.8,cluster='same'),story('b',1,.8,cluster='same'),story('c',1,-.8,'negative')])
    assert result['overall']['stories']==2 and result['overall']['label']=='neutral'
    assert len(result['stories'][0]['also_reported_by'])==1


def test_all_uncertain_or_missing_model_does_not_fabricate_bullish_direction():
    uncertain=analyse([story('a',1,.2,'uncertain')])
    assert uncertain['overall']['label']=='inconclusive' and uncertain['overall']['score'] is None
    assert analyse([story('a',1,None,'unavailable')])['overall']['label']=='unavailable'


def test_uncertain_classifications_cannot_overwhelm_a_supported_reading():
    result=analyse([story('clear',1,-.6,'negative')]+[story(str(i),1,.9,'uncertain') for i in range(5)])
    assert result['overall']['label']=='bearish' and result['overall']['scored_stories']==1
    assert result['overall']['score']==pytest.approx(-.6)
    assert len(result['explanation']['drivers'])==1
    assert all(a['weight']==0 for a in result['stories'] if a['stock_sentiment']['label']=='uncertain')


def test_summaries_use_feed_text_or_explicit_headline_fallback():
    source={'title':'Infosys reports earnings','feed_excerpt':'Infosys reported higher revenue in the quarter. The company retained its annual guidance. Management will discuss the results on Friday.'}
    summary=summarize_story(source)
    assert summary['method']=='extractive_feed_textrank'
    assert all(sentence.strip() in source['feed_excerpt'] for sentence in summary['text'].split('.') if sentence.strip())
    assert summarize_story({'title':'Only this headline'})['method']=='headline_only'
    assert len(summary['text'].split())<=81


def test_brief_contains_ten_individual_summaries_not_just_a_count():
    result=analyse([story(str(i),i+1) for i in range(14)])
    assert len(result['morning_brief']['entries'])==10
    assert all(e['summary']['text'] for e in result['morning_brief']['entries'])
    assert result['overall']['stories']==14  # The score is not restricted to ten display entries.


def test_stock_summary_keeps_target_sentence_in_a_multi_company_excerpt():
    item={'title':'Market preview','feed_excerpt':'Markets declined after a volatile week. Markets may see further volatility on Monday. Investors are monitoring volatile global markets. Infosys will announce its results on Friday.'}
    summary=summarize_story(item,'Infosys')
    assert 'Infosys will announce its results on Friday.' in summary['text']


def test_multi_stock_summary_cannot_describe_other_issuers_as_target_detail():
    item={'title':'Stocks to watch: Infosys, TCS and HDFC Bank','feed_excerpt':'HDFC Bank reported higher profits. The bank expanded its branch network.'}
    summary=summarize_story(item,'Infosys')
    assert summary['method']=='headline_only' and summary['text']==item['title']
    assert 'does not mention this stock' in summary['scope']


def test_different_stock_cannot_contribute():
    result=analyse([story('a',1),story('b',1,-.9,'negative','TCS.NS')])
    assert result['overall']['stories']==1 and result['overall']['label']=='bullish'


def test_stock_brief_freezes_xai_for_assistant_and_accepts_earnings_question(tmp_path):
    source=Source('fixture','Fixture','https://example.com/rss',('example.com',))
    engine=Mock();engine.status.return_value={'model_version':'test','trained_model_available':True}
    engine.analyse.return_value={'label':'positive','score':.6,'model_version':'test'}
    service=NewsService(NewsStore(tmp_path/'news.sqlite3'),engine,network_enabled=False)
    service.store.save(source,[{'title':'Infosys profit grows','url':'https://example.com/a',
        'published_at_utc':(datetime.now(timezone.utc)-timedelta(hours=1)).isoformat()}])
    result=service.stock_brief('Infosys')
    answer=service.explain(result['brief_id'],'Explain the profit news sentiment')
    assert 'tone score' in answer['answer'] and answer['forecast_probability'] is None
    assert answer['symbol']=='INFY.NS' and answer['citations'][0]['id']==result['stories'][0]['id']
    with pytest.raises(ValueError):service.stock_brief('ALL')


def test_editorial_watchlist_is_not_a_bullish_sentiment_vote(tmp_path):
    source=Source('fixture','Fixture','https://example.com/rss',('example.com',))
    engine=Mock();engine.status.return_value={'model_version':'test','trained_model_available':True}
    engine.analyse.return_value={'label':'positive','score':.8,'model_version':'test'}
    service=NewsService(NewsStore(tmp_path/'news.sqlite3'),engine,network_enabled=False)
    service.store.save(source,[{'title':'Stocks to watch: Infosys, TCS and HDFC Bank','url':'https://example.com/list',
        'published_at_utc':(datetime.now(timezone.utc)-timedelta(hours=1)).isoformat()}])
    result=service.stock_brief('Infosys',refresh=False)
    assert result['overall']['label']=='inconclusive' and result['overall']['score'] is None
    assert result['overall']['scored_stories']==0
    value=result['stories'][0]['stock_sentiment']
    assert value['label']=='uncertain' and value['underlying_model_label']=='positive'
    assert value['abstention_reason'] and result['stories'][0]['weight']==0


def test_market_quotes_are_real_bar_arithmetic_cached_and_scoped():
    data=pd.DataFrame({'Date':pd.to_datetime(['2026-10-22','2026-10-23']),'Close':[100.,110.]})
    client=Mock();client.fetch_with_metadata.return_value=MarketDataResult(data,'1d','1d','cache_hit','fixture',10,provider_name='Fixture')
    board=MarketBoard(lambda:client)
    result=board.quotes('INFY.NS')['quotes'][0]
    assert result['price']==110 and result['change_percent']==pytest.approx(10)
    assert result['provider']=='Fixture' and not result['close_verified']
    board.quotes('INFY.NS');assert client.fetch_with_metadata.call_count==1
    with pytest.raises(ValueError):board.quotes('AAPL')
    with pytest.raises(ValueError):board.quotes(','.join(i['symbol'] for i in board.catalog()['instruments'][:9]))


def test_quote_failure_is_missing_not_zero_or_synthetic():
    client=Mock();client.fetch_with_metadata.side_effect=RuntimeError('secret')
    result=MarketBoard(lambda:client).quotes('INFY.NS')['quotes'][0]
    assert result['price'] is None and 'secret' not in str(result)


def test_cache_upgrade_preserves_first_seen_and_isolates_older_writers(tmp_path):
    source=Source('fixture','Fixture','https://example.com/rss',('example.com',))
    old=NewsStore(tmp_path/'old.sqlite3')
    old.save(source,[{'title':'Infosys result','url':'https://example.com/a','published_at_utc':NOW.isoformat()}],now=NOW)
    upgraded=NewsStore(tmp_path/'stock.sqlite3',seed_from=old.path)
    before=upgraded.articles(cutoff=NOW)[0]
    assert before['first_seen_at_utc']==NOW.isoformat()
    old.save(source,[{'title':'Changed by an old process','url':'https://example.com/a','published_at_utc':NOW.isoformat()}],now=NOW+timedelta(seconds=1))
    assert upgraded.articles(cutoff=NOW+timedelta(seconds=2))[0]['id']==before['id']
    upgraded.save(source,[{'title':'Infosys result','url':'https://example.com/a','published_at_utc':NOW.isoformat(),'feed_excerpt':'The publisher supplied more detail.'}],now=NOW+timedelta(seconds=3))
    after=upgraded.articles(cutoff=NOW+timedelta(seconds=4))[0]
    assert after['first_seen_at_utc']>before['first_seen_at_utc'] and after['id']!=before['id']


@pytest.mark.parametrize('failed',[False,True])
def test_legacy_cache_gets_one_unconditional_excerpt_upgrade_then_bounded_retries(tmp_path,monkeypatch,failed):
    source=Source('fixture','Fixture','https://example.com/rss',('example.com',))
    monkeypatch.setattr('pattern_intelligence.news.service.registry',lambda:[source])
    monkeypatch.setattr('pattern_intelligence.news.service.social.status',lambda:{'enabled':False})
    store=NewsStore(tmp_path/'news.sqlite3')
    store.set_state('fixture',{'etag':'legacy','last_attempt_at_utc':datetime.now(timezone.utc).isoformat()})
    fetcher=Mock(return_value=([],{}),side_effect=RuntimeError('fixture') if failed else None)
    service=NewsService(store=store,fetcher=fetcher)
    assert service.refresh()['sources_attempted']==1
    fetcher.assert_called_once_with(source,{})
    assert service.refresh()['sources_attempted']==0
    assert store.state('fixture')['reader_version']==2
    assert store.state('fixture').get('parser_version')==(None if failed else 2)
