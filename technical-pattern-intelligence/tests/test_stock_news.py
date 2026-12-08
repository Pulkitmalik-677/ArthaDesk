from datetime import datetime,timedelta,timezone
import math
from unittest.mock import Mock

import pandas as pd
import pytest

from pattern_intelligence.news.stock import analyse_stock,summarize_story
from pattern_intelligence.news.service import NewsService
from pattern_intelligence.news.store import NewsStore
from pattern_intelligence.news.sources import Source,registry
from pattern_intelligence.market_board import MarketBoard
from pattern_intelligence.market_data import MarketDataResult

NOW=datetime(2026,10,25,6,tzinfo=timezone.utc)


def story(identifier,age,score=.6,label='positive',symbol='INFY.NS',cluster=None):
    return {'id':identifier,'title':f'Infosys report {identifier}','url':'https://example.com/'+identifier,
        'source_name':'Fixture','published_at_utc':(NOW-timedelta(hours=age)).isoformat() if age is not None else None,
        'first_seen_at_utc':NOW.isoformat(),'cluster_id':cluster or identifier,
        'entities':[{'symbol':symbol,'sentiment':{'label':label,'score':score,'class_scores':{'positive':.7,'negative':.1,'neutral':.2}}}]}


def analyse(rows):return analyse_stock({'symbol':'INFY.NS','articles':rows},NOW)


def test_stock_stays_at_24h_when_24h_has_enough_clear_stories():
    result=analyse([story('a',2,-.7,'negative'),story('b',3,-.6,'negative'),story('c',4,-.5,'negative'),story('older',30,.9)])
    assert result['window']['used_hours']==24 and not result['window']['expanded']
    assert len(result['stories'])==3 and result['overall']['label']=='bearish'


def test_window_widens_only_as_far_as_three_clear_stories():
    result=analyse([story('new',2),story('second',30),story('third',60),story('fourth',100)])
    assert result['window']['used_hours']==72 and result['window']['expanded']
    assert result['overall']['scored_stories']==3 and [a['id'] for a in result['stories']]==['new','second','third']
    assert 'Fewer than 3 clear stories in the last 24 hours' in result['window']['note']
    assert {'reason':'older than the time window used','count':1} in result['left_out']


def test_stories_without_a_clear_label_do_not_fill_the_window():
    rows=[story('a',1,.1,'uncertain'),story('b',2,.1,'uncertain'),story('c',3),story('d',30),story('e',40),story('f',100)]
    result=analyse(rows)
    assert result['window']['used_hours']==48 and result['overall']['scored_stories']==3


def test_a_thin_week_lists_every_story_it_has():
    result=analyse([story('new',2,-.7,'negative'),story('older',100,.9)])
    assert result['window']['used_hours']==168 and len(result['stories'])==2
    assert result['overall']['scored_stories']==2 and result['overall']['label']=='bearish'
    assert result['overall']['confidence']['counted_pairs']==2


def test_same_article_from_two_feeds_is_one_story_not_a_second_source(tmp_path):
    model=Mock();model.status.return_value={'model_version':'fixture','trained_model_available':True}
    model.analyse.return_value={'label':'positive','score':.7,'model_version':'fixture'}
    service=NewsService(NewsStore(tmp_path/'news.sqlite3'),model,network_enabled=False)
    item={'title':'Infosys signs a contract','url':'https://example.com/a',
          'published_at_utc':(datetime.now(timezone.utc)-timedelta(hours=1)).isoformat()}
    for identifier in ('companies','latest'):
        service.store.save(Source(identifier,'Publisher '+identifier,'https://example.com/rss',('example.com',)),[dict(item)])
    result=service.stock_brief('INFY.NS',refresh=False)
    assert result['overall']['stories']==1 and result['stories'][0]['also_reported_by']==[]
    assert result['funnel']['fetched']==1 and result['funnel']['this_company']==1


def test_a_busy_week_is_not_cut_at_a_thousand_stories(tmp_path):
    store=NewsStore(tmp_path/'news.sqlite3')
    store.save(Source('fixture','Fixture','https://example.com/rss',('example.com',)),
               [{'title':f'Story {i}','url':f'https://example.com/{i}','published_at_utc':None} for i in range(1200)])
    assert len(store.articles(5000))==1200


def test_every_enabled_feed_stays_on_a_publisher_already_approved():
    approved={'livemint.com','business-standard.com','moneycontrol.com','rbi.org.in','sebi.gov.in','cnbc.com'}
    enabled=[s for s in registry() if s.enabled and s.kind!='news_search']  # the company search has its own tests
    assert {d for s in enabled for d in s.domains}<=approved
    assert len(enabled)==10 and len({s.id for s in enabled})==10 and len({s.url for s in enabled})==10


@pytest.mark.parametrize('age,window',[(24,24),(25,48),(49,72),(73,168),(168,168)])
def test_a_single_story_is_found_in_the_shortest_window_that_holds_it(age,window):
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


# --- fields behind the dials ------------------------------------------------------------------------
def _pair(name, age, probs=None, label='positive', cluster=None, **sentiment):
    now = datetime.now(timezone.utc)
    value = {'label': label, 'score': None if probs is None else probs[2] - probs[0], 'scoring_state': 'scored', **sentiment}
    if probs is not None:
        value['class_scores'] = dict(zip(('negative', 'neutral', 'positive'), probs))
    published = None if age is None else (now - timedelta(hours=age)).isoformat()
    return {'id': name, 'cluster_id': cluster or name, 'title': f'Infosys story {name}', 'url': 'https://example.com/' + name,
            'source_name': 'Publisher', 'published_at_utc': published, 'first_seen_at_utc': now.isoformat(), 'feed_excerpt': '',
            'entities': [{'symbol': 'INFY.NS', 'mention': 'Infosys', 'sentiment': value}]}


def test_confidence_is_the_weighted_mean_of_the_top_class_over_counted_pairs_only():
    articles = [_pair('a', 0, (.1, .2, .7)), _pair('b', 12, (.9, .05, .05), label='negative'),
                _pair('c', 1, (.45, .1, .45), label='uncertain'), _pair('d', None, (0, 0, 1)), _pair('e', -3, (0, 0, 1)),
                _pair('f', 2, label='unavailable', scoring_state='evidence_cut_off'), _pair('g', 3, (0, 0, 1), cluster='a'),
                _pair('h', 40, (0, 0, 1)), _pair('i', 12, (.2, .2, .6))]
    result = analyse_stock({'symbol': 'INFY.NS', 'articles': articles,
                            'coverage': {'stored_stories': 30, 'stories_naming_a_listed_company': 12, 'matching_articles': 8}})
    confidence = result['overall']['confidence']
    # 'a' is fresh, 'b' and 'i' are one half-life old, so their weights are 1/2, 1/4 and 1/4.
    assert confidence['counted_pairs'] == result['overall']['scored_stories'] == 3 and confidence['minimum_pairs'] == 3
    assert confidence['value'] == pytest.approx((2 * .7 + .9 + .6) / 4, abs=1e-4)
    assert result['overall']['score'] == pytest.approx((2 * .6 - .85 + .4) / 4, abs=1e-4)  # the arithmetic is unchanged
    assert {row['reason']: row['count'] for row in result['left_out']} == {
        'older than the time window used': 1, 'repeat of the same headline': 1, 'no publication time': 1,
        'dated in the future': 1, 'no clear label from EAF-HAT': 1, 'evidence cut off': 1}
    assert result['funnel'] == {'fetched': 30, 'listed_company': 12, 'this_company': 8, 'in_window': 5,
                                'scored': 4, 'labelled': 3, 'counted': 3}


def test_confidence_has_no_value_without_a_counted_pair():
    result = analyse_stock({'symbol': 'INFY.NS', 'articles': [_pair('a', 1, label='unavailable', scoring_state='not_available')]})
    assert result['overall']['confidence'] == {'value': None, 'counted_pairs': 0, 'minimum_pairs': 3}
    assert result['left_out'] == [{'reason': 'model not available', 'count': 1}] and result['funnel']['scored'] == 0


def test_the_funnel_counts_stored_and_linked_stories(tmp_path):
    from pattern_intelligence.news.service import NewsService
    from pattern_intelligence.news.sources import Source
    from pattern_intelligence.news.store import NewsStore
    store = NewsStore(tmp_path / 'news.sqlite3')
    source = Source('mint', 'Mint', 'https://example.com/feed', ('example.com',), 'publisher', True, 'test')
    now = datetime.now(timezone.utc)
    store.save(source, [{'title': title, 'url': f'https://example.com/{i}', 'feed_excerpt': '',
                         'published_at_utc': (now - timedelta(hours=age)).isoformat()}
                        for i, (title, age) in enumerate([('Infosys profit grows', 1), ('Wipro wins an order', 2),
                                                          ('Rain slows the harvest', 3), ('Infosys in an old story', 300)])])

    class Off:
        def status(self):
            return {'model_version': None, 'inference_version': None}

        def analyse(self, *args, **kwargs):
            return {'label': 'unavailable', 'score': None, 'scoring_state': 'not_available'}

    result = NewsService(store=store, sentiment=Off(), network_enabled=False).stock_brief('INFY.NS', refresh=False)
    assert result['funnel'] == {'fetched': 3, 'listed_company': 2, 'this_company': 1, 'in_window': 1,
                                'scored': 0, 'labelled': 0, 'counted': 0}

