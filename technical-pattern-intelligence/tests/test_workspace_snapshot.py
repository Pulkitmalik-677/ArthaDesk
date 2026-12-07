import copy
import json

import numpy as np
import pandas as pd

from pattern_intelligence.workspace_snapshot import build_workspace_snapshot


def fixture():
    close = 100 + np.sin(np.arange(60)/3)*5
    frame = pd.DataFrame(dict(Date=pd.date_range('2026-01-01',periods=60),
                              Open=close, High=close+1, Low=close-1, Close=close, Volume=1000.))
    event = dict(pattern='BullishEngulfing',canonical_pattern='BullishEngulfing',display_name='Bullish engulfing',
                 bar_index=58,source='transparent_rule',expected_direction=1,shape_score=.8,
                 evidence_span={'start_index':57,'end_index':58,'scope':'morphology'})
    zone = dict(id='support',price=95.,lower=94.,upper=96.,role='support',origin_index=40,
                available_from_index=43,role_since_index=43,tests=2,breaks=0,polarity='original')
    scan = dict(recognition_observations=[event],level_analysis={'snapshots':[{'index':58,'zones':[zone]}]},momentum_analysis={})
    analysis = dict(symbol='RELIANCE.NS',interval='1d',provider='Software fixture',as_of='2026-03-01',market_cache={'status':'cache_hit'})
    return frame,scan,analysis


def test_snapshot_excludes_final_bar_and_links_exact_pattern_span():
    frame,scan,analysis=fixture()
    result=build_workspace_snapshot(frame,scan,analysis)
    assert result['sequence']['context_window_indices']==[54,55,56,57,58]
    assert result['analysis_index']==58 and result['forming_index']==59
    ref=next(r for r in result['references'] if r['kind']=='pattern')
    assert (ref['start_index'],ref['end_index'])==(57,58)
    assert result['history']['forecast_probability'] is None
    assert result['assistant']['llm_connected'] is False
    json.dumps(result,allow_nan=False)


def test_forming_price_revision_preserves_frozen_snapshot():
    frame,scan,analysis=fixture()
    before=build_workspace_snapshot(frame,scan,analysis)
    frame.loc[59,['Open','High','Low','Close','Volume']]=[200,300,150,250,999999]
    assert build_workspace_snapshot(frame,scan,analysis)==before


def test_completed_revision_changes_identity():
    frame,scan,analysis=fixture()
    before=build_workspace_snapshot(frame,scan,analysis)
    frame.loc[58,'Close']+=.5
    assert build_workspace_snapshot(frame,scan,analysis)['snapshot_id']!=before['snapshot_id']


def test_future_levels_and_future_patterns_never_enter_snapshot():
    frame,scan,analysis=fixture()
    baseline=build_workspace_snapshot(frame,scan,analysis)
    future=copy.deepcopy(scan['level_analysis']['snapshots'][0])
    future['index']=59
    future['zones'][0]['lower']=200
    scan['level_analysis']['snapshots'].append(future)
    event=copy.deepcopy(scan['recognition_observations'][0]);event['bar_index']=59
    event['evidence_span']['end_index']=59;scan['recognition_observations'].append(event)
    assert build_workspace_snapshot(frame,scan,analysis)==baseline


def test_snapshot_does_not_mutate_scan_levels():
    frame,scan,analysis=fixture();before=copy.deepcopy(scan)
    build_workspace_snapshot(frame,scan,analysis)
    assert scan==before


def test_one_bar_abstains_without_indexing_previous_history():
    frame,scan,analysis=fixture()
    result=build_workspace_snapshot(frame.iloc[:1],scan,analysis)
    assert result['sequence'] is None and result['regime'] is None and result['references']==[]


def test_rolling_vwap_is_past_only_and_zero_volume_is_unavailable():
    frame,scan,analysis=fixture()
    expected=(((frame.High+frame.Low+frame.Close)/3)*frame.Volume).iloc[39:59].sum()/frame.Volume.iloc[39:59].sum()
    assert build_workspace_snapshot(frame,scan,analysis)['regime']['rolling_vwap_20']==expected
    frame['Volume']=0
    assert build_workspace_snapshot(frame,scan,analysis)['regime']['rolling_vwap_20'] is None


def test_later_confirmation_is_not_backdated_into_latest_five():
    frame,scan,analysis=fixture()
    scan['recognition_observations'][0]['candle_review']={
        'context_compatible':True,'confirmation_index':59,'follow_through':'range_follow_through'}
    result=build_workspace_snapshot(frame,scan,analysis)
    assert result['sequence']['patterns'][0]['close_review_by_flip']=='not_known_by_flip'


def test_cache_and_forming_timestamp_changes_do_not_break_evidence_identity():
    frame,scan,analysis=fixture()
    before=build_workspace_snapshot(frame,scan,analysis)
    analysis['market_cache']['status']='refreshed'
    analysis['as_of']='2026-03-01 12:00'
    after=build_workspace_snapshot(frame,scan,analysis)
    assert after['snapshot_id']==before['snapshot_id']
    assert after['feed_state']!=before['feed_state']
