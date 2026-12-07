import copy
import numpy as np
import pytest
from pattern_intelligence.model_improvement import vector, fit_candidate, predict_candidate, select_candidate, CANDIDATES
from pattern_intelligence.transition_research import BASE,SEQUENCE


def rows():
    rng=np.random.default_rng(4);result=[]
    for i in range(90):
        x=dict(zip(BASE+SEQUENCE,rng.normal(size=len(BASE+SEQUENCE))))
        x.update(direction=1 if i%2 else -1,close_location=.2)
        result.append({'id':str(i),'index':i*50,'feature_start':i*50-40,'label_end':i*50+5,
                       'features':x,'targets':{'positive_return':i%3==0}})
    return result


def test_normalization_mirrors_bearish_close_position_without_mutation():
    r=rows()[0];before=copy.deepcopy(r)
    assert vector(r,True)[(BASE+SEQUENCE).index('close_location')]==.8
    assert r==before


@pytest.mark.parametrize('name',CANDIDATES)
def test_prediction_does_not_read_labels(name):
    data=rows();bundle=fit_candidate(data[:60],'positive_return',name)
    test=data[60:];expected=predict_candidate(bundle,test)
    unlabeled=[{'features':r['features']} for r in test]
    np.testing.assert_array_equal(expected,predict_candidate(bundle,unlabeled))
    assert np.isfinite(expected).all() and ((expected>=0)&(expected<=1)).all()


def test_selection_purges_every_fold_and_respects_probability_guardrail():
    selection,_=select_candidate(rows(),'positive_return')
    assert selection['selected'] in selection['qualified_candidates']
    assert selection['metrics'][selection['selected']]['brier']<=selection['probability_error_ceiling']+1e-12
    for fold in selection['folds']:
        assert fold['maximum_training_label_end']<fold['minimum_validation_feature_start']
        assert not set(fold['train_ids'])&set(fold['validation_ids'])


def test_too_little_development_does_not_select_model():
    selection,_=select_candidate(rows()[:20],'positive_return')
    assert selection['selected'] is None
