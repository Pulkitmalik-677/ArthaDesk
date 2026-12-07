"""Context and aggregation contracts, not independent live sentiment labels."""
from datetime import datetime,timedelta,timezone
from unittest.mock import Mock

import pytest

from eafhat_fakes import engine as fake_engine,scored

from pattern_intelligence.news.entities import ENTITIES,link_entities,target_context
from pattern_intelligence.news.sentiment import SentimentEngine
from pattern_intelligence.news.service import NewsService
from pattern_intelligence.news.sources import Source
from pattern_intelligence.news.stock import analyse_stock
from pattern_intelligence.news.store import NewsStore

NOW=datetime(2026,10,26,6,tzinfo=timezone.utc)


def row(i,score,label,source='Mint · Markets',age=1):
    return {'id':str(i),'title':f'Infosys report {i}','url':f'https://example.com/{i}',
            'cluster_id':str(i),'source_name':source,'published_at_utc':(NOW-timedelta(hours=age)).isoformat(),
            'entities':[{'symbol':'INFY.NS','sentiment':{'score':score,'label':label}}]}


def analyse(rows):return analyse_stock({'symbol':'INFY.NS','articles':rows},NOW)


@pytest.mark.parametrize('headline,symbol,expected',[
    ('Reliance Power grows while Reliance profits fall','RELIANCE.NS','TARGET profits fall'),
    ('Reliance on exports grows while Reliance profits fall','RELIANCE.NS','TARGET profits fall'),
    ('SBI Life grows while SBI profits fall','SBIN.NS','TARGET profits fall'),
    ('Bank Nifty falls while Nifty rises','^NSEI','TARGET rises'),
    ('Nifty IT rises but Nifty falls','^NSEI','TARGET falls'),
])
def test_valid_later_mention_is_found_and_its_own_clause_is_scored(headline,symbol,expected):
    entity=next(e for e in link_entities(headline) if e['symbol']==symbol)
    context=target_context(headline,entity['mention'],(entity['start'],entity['end']))
    assert context['text']==expected
    assert headline[slice(*context['evidence_span'])]==context['evidence']
    assert context['mention_span']==[entity['start'],entity['end']]


@pytest.mark.parametrize('span',[(0,1),(-1,7),(0,100),(True,7),('0',7)])
def test_invalid_target_span_abstains_instead_of_falling_back(span):
    assert target_context('Infosys profits rise','Infosys',span) is None


def test_repeated_aliases_use_distinct_cache_keys_and_versioned_input_policy(tmp_path,monkeypatch):
    # In clause mode each occurrence is scored on its own clause. (In headline mode the headline is the same for both.)
    monkeypatch.setattr('pattern_intelligence.news.sentiment.INPUT_MODE','clause')
    engine,scorer=fake_engine(tmp_path,probs=lambda entity,aspect,text:(.8,.1,.1) if 'falls' in text else (.1,.1,.8))
    headline='SBI rises while SBI falls';start=headline.rindex('SBI')
    a=scored(engine,headline,'SBI',(0,3));b=scored(engine,headline,'SBI',(start,start+3))
    assert a['label']=='positive' and b['label']=='negative'
    assert a['evidence']=='SBI rises' and b['evidence']=='SBI falls'
    assert a['inference_version']==engine.status()['inference_version']
    assert a['model_version']==b['model_version']
    assert engine.analyse(headline,'SBI')['inference_version']!=a['inference_version']
    assert len(scorer.calls)>=1 and engine.cache.count()==2


def mock_service(tmp_path):
    model=Mock();model.status.return_value={'model_version':'fixture','inference_version':'input-fixture','trained_model_available':True}
    model.analyse.return_value={'label':'positive','score':.7,'model_version':'fixture','inference_version':'input-fixture'}
    return NewsService(NewsStore(tmp_path/'news.sqlite3'),model,network_enabled=False)


def test_excerpt_link_cannot_be_rerouted_to_ambiguous_headline_substring(tmp_path):
    service=mock_service(tmp_path);source=Source('fixture','Fixture','https://example.com/rss',('example.com',))
    excerpt='Reliance profits fell after weak demand.'
    service.store.save(source,[{'title':'Reliance Retail expands its network','feed_excerpt':excerpt,'url':'https://example.com/a',
        'published_at_utc':(datetime.now(timezone.utc)-timedelta(hours=1)).isoformat()}])
    result=service.stock_brief('RELIANCE.NS',refresh=False)
    service.sentiment.analyse.assert_called_once_with(excerpt,'Reliance',span=(0,8),entity_name=ENTITIES['RELIANCE.NS'][0])
    value=result['stories'][0]['stock_sentiment']
    assert value['input_scope']=='publisher_feed_excerpt'
    assert result['stories'][0]['entities'][0]['point_in_time_evidence']['model_version']=='input-fixture'


def test_stored_generic_reliance_never_enters_stock_window_or_sentiment(tmp_path):
    service = mock_service(tmp_path)
    source = Source('fixture', 'Fixture', 'https://example.com/rss', ('example.com',))
    now = datetime.now(timezone.utc)
    genuine = 'Reliance reports higher quarterly profit'
    service.store.save(source, [
        {'title': 'A deepening reliance on external demand leaves China more exposed',
         'url': 'https://example.com/china', 'published_at_utc': (now-timedelta(hours=1)).isoformat()},
        {'title': 'Global markets update', 'feed_excerpt': 'Reliance on exports leaves China exposed.',
         'url': 'https://example.com/world', 'published_at_utc': (now-timedelta(hours=2)).isoformat()},
        {'title': genuine, 'url': 'https://example.com/company',
         'published_at_utc': (now-timedelta(hours=30)).isoformat()},
    ])

    result = service.stock_brief('reliance', refresh=False)

    assert len(service.store.articles()) == 3  # Preserve immutable publisher records.
    assert result['window']['used_hours'] == 48
    assert [story['title'] for story in result['stories']] == [genuine]
    assert [driver['title'] for driver in result['explanation']['drivers']] == [genuine]
    service.sentiment.analyse.assert_called_once_with(genuine, 'Reliance', span=(0, 8), entity_name=ENTITIES['RELIANCE.NS'][0])


def test_selected_stock_is_not_lost_after_eight_earlier_issuer_mentions(tmp_path):
    service=mock_service(tmp_path);source=Source('fixture','Fixture','https://example.com/rss',('example.com',))
    title='TCS, Reliance Industries, HDFC Bank, ICICI Bank, SBI, ITC, Airtel, Wipro and Infosys report earnings'
    assert not any(e['symbol']=='INFY.NS' for e in link_entities(title))
    service.store.save(source,[{'title':title,'url':'https://example.com/a','published_at_utc':datetime.now(timezone.utc).isoformat()}])
    result=service.stock_brief('Infosys',refresh=False)
    assert result['overall']['stories']==1


def test_neutral_balance_of_opposites_is_not_called_neutral_language():
    result=analyse([row(1,.8,'positive'),row(2,-.8,'negative')]);checks=result['evidence_checks']
    assert result['overall']['label']=='neutral'
    assert checks['reading']=='balanced_opposing_news' and checks['opposing_classifications']
    assert checks['leave_one_out']['label_changes']==2
    assert {r['label_without_story'] for r in checks['leave_one_out']['results']}=={'bullish','bearish'}
    assert all(d['without_story']['label_changed'] for d in result['explanation']['drivers'])


def test_genuine_neutral_language_has_no_opposing_coverage_warning():
    checks=analyse([row(1,0,'neutral'),row(2,0,'neutral')])['evidence_checks']
    assert checks['reading']=='neutral_language' and not checks['opposing_classifications']
    assert checks['leave_one_out']['label_changes']==0


def test_two_feeds_from_one_publisher_are_not_independent_publishers():
    checks=analyse([row(1,.8,'positive'),row(2,.7,'positive','Mint · Companies')])['evidence_checks']
    assert checks['publisher_count']==1 and checks['publisher_weights'][0]['weight']==pytest.approx(1)
    assert any(w['code']=='publisher_concentration' for w in checks['warnings'])
    assert checks['effective_weight_count']==pytest.approx(2)


def test_removing_only_story_means_no_evidence_not_neutral():
    checks=analyse([row(1,.8,'positive')])['evidence_checks']
    removal=checks['leave_one_out']['results'][0]
    assert removal['score_without_story'] is None and removal['label_without_story']=='unavailable'


def test_removal_checks_match_fresh_independent_reaggregation_of_same_window():
    rows=[row(1,.9,'positive',age=1),row(2,-.8,'negative','Business Standard · Markets',age=10),row(3,.1,'neutral',age=2)]
    result=analyse(rows)
    for alternative in result['evidence_checks']['leave_one_out']['results']:
        rebuilt=analyse([r for r in rows if r['id']!=alternative['id']])
        assert alternative['score_without_story']==pytest.approx(rebuilt['overall']['score'])
        assert alternative['label_without_story']==rebuilt['overall']['label']


def test_uncertain_coverage_has_no_invented_sensitivity_or_publishers():
    checks=analyse([row(1,.8,'uncertain')])['evidence_checks']
    assert checks['classified_share']==0 and checks['publisher_count']==0
    assert checks['leave_one_out']['tested_stories']==0 and checks['effective_weight_count']==0


def test_quality_question_uses_evidence_checks_and_buyback_is_not_buy_advice(tmp_path):
    service=mock_service(tmp_path);source=Source('fixture','Fixture','https://example.com/rss',('example.com',))
    service.store.save(source,[{'title':'Infosys announces a buyback','url':'https://example.com/a',
        'published_at_utc':(datetime.now(timezone.utc)-timedelta(hours=1)).isoformat()}])
    result=service.stock_brief('Infosys',refresh=False)
    assert 'Removing one story' in service.explain(result['brief_id'],'How stable is this reading?')['answer']
    assert 'tone score' in service.explain(result['brief_id'],'Explain the buyback announcement')['answer']
    assert 'cannot establish a buy/sell' in service.explain(result['brief_id'],'Should I buy Infosys?')['answer']
