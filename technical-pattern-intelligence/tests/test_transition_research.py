import numpy as np
import pandas as pd
from pattern_intelligence.momentum import indicators
from pattern_intelligence.transition_research import features, barrier_outcome, fixed_rule, evaluate_split, make_dataset, aged_trend_comparison
from pattern_intelligence.transition_research import purged_training, deployment_review, metric
from pattern_intelligence.transition_research import paired_comparison


def test_paired_identical_predictions_have_zero_gain():
    rows=[{'actual':i%2,'scores':{'sequence_logistic':.6,'historical_frequency':.6}} for i in range(25)]
    result=paired_comparison(rows)
    assert result['accuracy_gain']=={'estimate':0.,'bootstrap_95':[0.,0.]}
    assert result['brier_improvement']=={'estimate':0.,'bootstrap_95':[0.,0.]}
    assert result==paired_comparison(rows)


def test_paired_comparison_direction_and_small_sample():
    rows=[{'actual':1,'scores':{'sequence_logistic':.9,'historical_frequency':.1}}]*25
    result=paired_comparison(rows)
    assert result['accuracy_gain']['estimate']==1
    assert result['brier_improvement']['estimate']>0
    assert paired_comparison(rows[:2])['status']=='insufficient_sample'


def test_purge_excludes_equal_boundary_future_and_duplicate_events():
    test=[{'id':'test','feature_start':100}]
    candidates=[{'id':'safe','label_end':99}, {'id':'equal','label_end':100},
                {'id':'future','label_end':101}, {'id':'test','label_end':90}]
    assert [r['id'] for r in purged_training(candidates,test)]==['safe']


def test_single_class_metrics_do_not_claim_balanced_accuracy():
    result=metric([1,1,1],[.9,.9,.9])
    assert result['class_counts']=={'negative':0,'positive':3}
    assert result['balanced_accuracy'] is None


def test_readiness_blocks_small_sample_and_worse_probability_error():
    m=metric([0,1]*5,[.8,.2]*5)
    b=metric([0,1]*5,[.5]*10)
    result={'holdout_results':{'positive_return':{'metrics':{
        'sequence_logistic':m,'historical_frequency':b}}},'walk_forward':{}}
    review=deployment_review(result)
    assert not review['promotion_allowed']
    reasons=review['targets']['positive_return']['reasons']
    assert 'Fewer than 100 holdout cases' in reasons
    assert 'Probability error does not beat historical frequency' in reasons


def test_good_retrospective_metrics_never_auto_promote():
    m=metric([0,1]*100,[.1,.9]*100)
    b=metric([0,1]*100,[.5]*200)
    metrics={'sequence_logistic':m,'historical_frequency':b}
    result={'holdout_results':{'persistence':{'metrics':metrics}},
            'walk_forward':{'persistence':{'pooled_metrics':metrics}}}
    review=deployment_review(result)
    assert review['targets']['persistence']['status']=='external_validation_required'
    assert review['promotion_allowed'] is False

def frame():
    close=100+np.sin(np.arange(100)/4)*5
    return indicators(pd.DataFrame({'Date':pd.date_range('2020-01-01',periods=100),
        'Open':close,'High':close+1,'Low':close-1,'Close':close,'Volume':100.}))

def test_sequence_features_ignore_future_prices():
    data=frame();before=features(data,50,1)
    data.loc[51:,'Close']=10000
    assert features(data,50,1)==before

def test_barrier_same_bar_is_ambiguous_and_open_gap_order_is_respected():
    data=frame();data.loc[50,'event_atr']=2
    data.loc[51,['Open','High','Low','Close']]=[100,103,97,100]
    assert barrier_outcome(data,50,1)=='ambiguous'
    data.loc[51,['Open','High','Low','Close']]=[100,101,99,100]
    data.loc[52,['Open','High','Low','Close']]=[103,104,97,100]
    assert barrier_outcome(data,50,1)=='target'

def test_fixed_rule_is_declared_and_not_outcome_dependent():
    assert fixed_rule({'five_bar_move':1,'range_break':1,'histogram_signed':.1})==1
    assert fixed_rule({'five_bar_move':1,'range_break':0,'histogram_signed':.1})==0

def test_small_sample_does_not_train_fake_model():
    rows=[{'targets':{'positive_return':1}}]*10
    summary,models,predictions=evaluate_split(rows,rows,'positive_return')
    assert summary['status']=='insufficient_sample' and not models and not predictions

def test_aged_cohort_does_not_use_current_future_bar():
    data=frame()
    records=[{'index':45,'time':'first','features':{'direction':1}},
             {'index':90,'time':'last','features':{'direction':1}}]
    before=aged_trend_comparison(data,records)
    data.loc[99,['Open','High','Low','Close']]=10000
    assert aged_trend_comparison(data,records)==before
