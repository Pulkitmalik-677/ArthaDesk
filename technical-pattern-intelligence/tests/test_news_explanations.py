from eafhat_fakes import engine as fake_engine,scored


def test_eafhat_result_has_no_word_cues_and_is_not_presented_as_causal(tmp_path):
    engine,_=fake_engine(tmp_path)
    value=scored(engine,'Infosys profit grows','Infosys',name='Infosys')
    assert 'text_cues' not in value and 'cue_kind' not in value
    assert 'Not a causal explanation' in value['explanation']
    assert value['forecast_probability'] is None


class _Adjustable:
    """Not a model: returns whatever score the test sets."""
    def __init__(self):self.score=.8
    def status(self):return {'model_version':'sha256:test','inference_version':'sha256:test'}
    def analyse(self,*args,**kwargs):
        label='positive' if self.score>0 else 'negative'
        return {'label':label,'score':self.score,'class_scores':{label:abs(self.score)},'scoring_state':'scored'}


def _service_with_one_story(tmp_path):
    from datetime import datetime,timedelta,timezone
    from pattern_intelligence.news.service import NewsService
    from pattern_intelligence.news.sources import Source
    from pattern_intelligence.news.store import NewsStore
    store=NewsStore(tmp_path/'news.sqlite3')
    source=Source('mint','Mint','https://example.com/feed',('example.com',),'publisher',True,'test')
    store.save(source,[{'title':'Infosys profit grows','url':'https://example.com/a','feed_excerpt':'',
                        'published_at_utc':(datetime.now(timezone.utc)-timedelta(hours=2)).isoformat()}])
    model=_Adjustable()
    return NewsService(store=store,sentiment=model,network_enabled=False),model


def test_stock_briefing_id_changes_with_the_score_and_the_old_id_keeps_the_old_content(tmp_path):
    service,model=_service_with_one_story(tmp_path)
    first=service.stock_brief('INFY.NS',refresh=False)
    assert service.stock_brief('INFY.NS',refresh=False)['brief_id']==first['brief_id']
    model.score=-.8
    second=service.stock_brief('INFY.NS',refresh=False)
    assert [a['id'] for a in second['stories']]==[a['id'] for a in first['stories']]
    assert second['brief_id']!=first['brief_id']
    old=service.explain(first['brief_id'],'Why is the overall news tone like this?')
    new=service.explain(second['brief_id'],'Why is the overall news tone like this?')
    assert '+80.0/100' in old['answer'] and old['brief_id']==first['brief_id']
    assert '-80.0/100' in new['answer'] and new['brief_id']==second['brief_id']


def test_market_briefing_id_changes_with_the_score_and_the_old_id_keeps_the_old_content(tmp_path):
    service,model=_service_with_one_story(tmp_path)
    first=service.brief('ALL',refresh=False)
    repeat=service.brief('ALL',refresh=False)
    assert repeat['brief_id']==first['brief_id']
    model.score=-.8
    second=service.brief('ALL',refresh=False)
    assert [a['id'] for a in second['articles']]==[a['id'] for a in first['articles']]
    assert second['brief_id']!=first['brief_id']
    assert service.explain(first['brief_id'],'Summarize this briefing')['as_of_utc']==repeat['as_of_utc']
    frozen=service._snapshots[first['brief_id']][1]
    assert frozen['articles'][0]['entities'][0]['sentiment']['score']==.8 and frozen['watch'][0]['positive']==1

