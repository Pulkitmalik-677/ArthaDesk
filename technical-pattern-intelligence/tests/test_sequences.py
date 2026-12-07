import pandas as pd
from pattern_intelligence.sequences import transition_sequence

def fixture():
    frame=pd.DataFrame({'Date':pd.date_range('2026-01-01',periods=20),'Open':100.,'High':102.,'Low':98.,'Close':99.})
    event={'pattern':'EveningStar','source':'transparent_rule','bar_index':10,'expected_direction':-1,'shape_score':.8,'role':'reversal'}
    return frame,event

def test_multi_candle_span_and_no_future_evidence():
    frame,event=fixture()
    result=transition_sequence(frame,{'index':10,'direction':-1},[event,dict(event,bar_index=11)])
    assert len(result['patterns'])==1
    assert result['patterns'][0]['highlight_indices']==[8,9,10]
    assert result['context_window_indices']==[6,7,8,9,10]
    frame.loc[11:,'Close']=1000
    assert result==transition_sequence(frame,{'index':10,'direction':-1},[event])

def test_support_and_conflict_retained_without_forced_best_label():
    frame,event=fixture()
    result=transition_sequence(frame,{'index':10,'direction':-1},[event,dict(event,pattern='BullishEngulfing',expected_direction=1)])
    assert {p['relationship_to_flip'] for p in result['patterns']}=={'directionally_aligned','directionally_opposed'}

def test_variable_span_explicitly_not_invented():
    frame,event=fixture()
    result=transition_sequence(frame,{'index':10,'direction':-1},[dict(event,pattern='TA-Lib CDLHIKKAKE')])
    assert result['patterns'][0]['span_scope']=='detection_candle_only'

def test_duplicate_span_groups_are_not_independent_votes():
    frame,event=fixture()
    result=transition_sequence(frame,{'index':10,'direction':-1},[event,dict(event,pattern='MorningStar',expected_direction=1)])
    assert len(result['morphology_groups'])==1
    assert len(result['morphology_groups'][0]['labels'])==2

def test_range_rejection_uses_only_closes_up_to_anchor():
    frame,event=fixture()
    frame.loc[11,'Close']=103
    result=transition_sequence(frame,{'index':11,'direction':1},[event])
    assert result['patterns'][0]['development_by_flip']=='range_rejected'


def test_later_close_review_does_not_leak_into_flip():
    frame,event=fixture()
    event['candle_review']={'context_compatible':False,'prior_trend':{'state':'sideways'},
                           'location':'near_resistance','confirmation_index':13,'follow_through':'close_confirmation'}
    result=transition_sequence(frame,{'index':10,'direction':-1},[event])
    review=result['patterns'][0]
    assert review['context_aligned'] is False
    assert review['close_review_by_flip']=='not_known_by_flip'
    event['candle_review']['follow_through']='invalidated_on_close'
    assert result==transition_sequence(frame,{'index':10,'direction':-1},[event])
