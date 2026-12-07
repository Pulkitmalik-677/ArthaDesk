import copy

from scripts.check_live_patterns import inspect_payload


def fixture():
    bars=[{'time':1,'open':11.,'high':12.,'low':9.,'close':10.},
          {'time':2,'open':9.5,'high':12.,'low':9.,'close':11.5},
          {'time':3,'open':11.,'high':12.,'low':10.,'close':11.2}]
    event={'bar_index':1,'chart_time':2,'pattern':'BullishEngulfing','canonical_pattern':'BullishEngulfing',
           'display_name':'Bullish Engulfing','source':'transparent_rule','signal_state':'confirmed',
           'shape_score':.8,'evidence_span':{'start_index':0,'end_index':1,'bar_count':2,'scope':'pattern_candles'},
           'candle_review':{'confirmation_index':None}}
    return {'analysis':{'symbol':'TEST.NS','interval':'3m','as_of':'2026-01-01','detected_signals':[event],
        'feed_health':{'status':'recent_bar'},'workspace_snapshot':{'analysis_index':1,'forming_index':2,
            'references':[{'id':'p','start_index':0,'end_index':1}]}},
        'chart':{'candles':bars,'inspection':[{}, {}, {}],'volume':[{'value':100}]*3,'vwap_20':[]}}


def test_live_probe_accepts_valid_evidence_without_mutating_payload():
    payload=fixture();before=copy.deepcopy(payload)
    result=inspect_payload(payload,'TEST.NS','3m')
    assert result['passed'] and result['body_containment_checks']==1
    assert result['recent_historical_matches']==1 and result['unverified_matches']==0
    assert result['review_samples'][0]['span']==[0,1]
    assert payload==before


def test_live_probe_detects_a_named_body_geometry_contradiction():
    payload=fixture();payload['chart']['candles'][1].update(open=10.2,close=10.5)
    result=inspect_payload(payload,'TEST.NS','3m')
    assert not result['passed'] and any('Body-containment contradiction' in f for f in result['failures'])


def test_live_probe_rejects_final_bar_as_follow_through_or_frozen_reference():
    payload=fixture();payload['analysis']['detected_signals'][0]['candle_review']['confirmation_index']=2
    payload['analysis']['workspace_snapshot']['references'][0]['end_index']=2
    result=inspect_payload(payload,'TEST.NS','3m')
    assert any('follow-through' in f for f in result['failures'])
    assert any('snapshot reference' in f for f in result['failures'])


def test_live_probe_rejects_proxy_index_volume_and_wrong_scope():
    payload=fixture();payload['analysis']['symbol']='^NSEI'
    result=inspect_payload(payload,'^NSEI','3m')
    assert not result['passed'] and any('proxy volume' in f for f in result['failures'])
    payload['chart']['volume']=[{'value':0}]*3
    assert inspect_payload(payload,'^NSEI','3m')['passed']
    assert not inspect_payload(payload,'RELIANCE.NS','3m')['passed']


def test_live_probe_checks_hikkake_prices_not_only_provenance_fields():
    payload=fixture();bars=payload['chart']['candles']
    bars[0].update(high=12.,low=8.);bars[1].update(open=10.,high=11.,low=9.,close=10.5)
    bars[2].update(open=11.,high=12.,low=10.,close=11.5)
    bars.append({**bars[2],'time':4})
    payload['chart']['inspection'].append({});payload['chart']['volume'].append({'value':100})
    payload['analysis']['workspace_snapshot'].update(analysis_index=2,forming_index=3)
    event=payload['analysis']['detected_signals'][0]
    event.update(pattern='TA-Lib CDLHIKKAKE',canonical_pattern='TA-Lib CDLHIKKAKE',display_name='Hikkake',
        source='ta_lib',bar_index=2,chart_time=3,ta_value=-100,ta_setup_index=2,expected_direction=-1,
        evidence_span={'start_index':0,'end_index':2,'bar_count':3,'scope':'pattern_candles'})
    assert inspect_payload(payload,'TEST.NS','3m')['hikkake_geometry_checks']==1
    assert inspect_payload(payload,'TEST.NS','3m')['passed']
    bars[1]['high']=13.
    assert any('Hikkake geometry contradiction' in f for f in inspect_payload(payload,'TEST.NS','3m')['failures'])
