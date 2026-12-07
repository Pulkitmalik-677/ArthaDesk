import pandas as pd
from pattern_intelligence.window_analysis import window_analysis

def fixture():
    data=pd.DataFrame({'Date':pd.date_range('2026-01-01',periods=40),'Open':[100.]*40,'Close':[101.]*40})
    def event(i,direction=1):
        return {'pattern':'Example','expected_direction':direction,'bar_index':i,'chart_time':i,
                'shape_score':.8,'context_score':.6,'source':'transparent_rule'}
    return data,event

def test_history_precedes_window_and_deduplicates_overlapping_outcomes():
    data,event=fixture()
    result=window_analysis(data,[event(i) for i in [1,2,7,26,30,39]])
    row=result['rows'][0]
    assert row['sample_size']==2  # 2 overlaps 1; 26 exits inside inspected window
    assert row['wins']==2
    assert len(row['hits'])==10 and sum(row['hits'])==2
    assert row['evidence_status']=='insufficient_sample'
    assert row['wilson_95'][0]<1

def test_current_prices_do_not_change_historical_rate():
    data,event=fixture()
    events=[event(1),event(7),event(39)]
    before=window_analysis(data,events)['rows'][0]
    data.loc[30:,'Close']=1
    after=window_analysis(data,events)['rows'][0]
    assert before['observed_success_rate']==after['observed_success_rate']

def test_neutral_is_not_scored_as_trade():
    data,event=fixture()
    row=window_analysis(data,[event(1,0),event(39,0)])['rows'][0]
    assert row['observed_success_rate'] is None and row['evidence_status']=='not_directional'
