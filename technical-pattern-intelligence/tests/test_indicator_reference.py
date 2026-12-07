"""Synthetic comparator tests; NOT independent indicator validation."""
import copy
import numpy as np
import pytest
from pattern_intelligence.chart_export import report_frame
from pattern_intelligence.momentum import indicators
from pattern_intelligence.indicator_reference import reference_template, compare_reference, FIELDS


def fixture():
    prices=100+np.sin(np.arange(180)/6)*10
    report={'symbol':'TEST','interval':'1d','input_candles':[
        {'time':1600000000+i*86400,'open':float(p),'high':float(p+1),
         'low':float(p-1),'close':float(p)} for i,p in enumerate(prices)]}
    computed=indicators(report_frame(report))
    reference=reference_template(report)
    reference.update(reference_source='Synthetic self-copy for comparator tests only',initialization_notes='Same synthetic history')
    reference['rows']=[]
    for i in range(110,160):
        reference['rows'].append(dict(report['input_candles'][i],**{k:float(computed[k].iloc[i]) for k in FIELDS}))
    return report,reference


def test_exact_fixture_and_mismatch_detection():
    report,reference=fixture()
    assert compare_reference(report,reference)['status']=='reference_comparison_passed'
    reference['rows'][0]['macd']+=1
    result=compare_reference(report,reference)
    assert result['status']=='indicator_mismatch'
    assert result['summary']['macd']['mismatches']==1


def test_different_feed_cannot_pass_indicator_comparison():
    report,reference=fixture();reference['rows'][0]['close']+=.5
    result=compare_reference(report,reference)
    assert result['status']=='insufficient_or_incompatible_reference'
    assert result['excluded_rows'][0]['reason']=='different_source_candles'


def test_blank_template_does_not_manufacture_validation():
    report,_=fixture();template=reference_template(report)
    assert all(row[k] is None for row in template['rows'] for k in FIELDS)
    with pytest.raises(ValueError):compare_reference(report,template)


def test_unmatched_timestamp_and_null_indicators_disclosed():
    report,reference=fixture();reference['rows'][0]['time']+=1
    reference['rows'][1]['supertrend']=None
    result=compare_reference(report,reference)
    assert [r['reason'] for r in result['excluded_rows']]==['timestamp_not_in_scan','incomplete_reference']


@pytest.mark.parametrize('mutation',['duplicate','settings','nan','symbol'])
def test_bad_reference_rejected(mutation):
    report,reference=fixture()
    if mutation=='duplicate':reference['rows'].append(copy.deepcopy(reference['rows'][0]))
    elif mutation=='settings':reference['settings']={'supertrend':[10,3],'macd':[12,26,9]}
    elif mutation=='nan':reference['rows'][0]['macd']=float('nan')
    else:reference['symbol']='OTHER'
    with pytest.raises(ValueError):compare_reference(report,reference)


def test_small_reference_does_not_pass():
    report,reference=fixture();reference['rows']=reference['rows'][:2]
    assert compare_reference(report,reference)['status']=='insufficient_or_incompatible_reference'
