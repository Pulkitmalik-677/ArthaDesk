import json
import numpy as np
import pandas as pd
from pattern_intelligence.momentum import indicators, analyse_momentum, outcome

def data(values):
    return pd.DataFrame({'Date':pd.date_range('2024-01-01',periods=len(values)),
                         'Open':values,'High':np.array(values)+1,'Low':np.array(values)-1,
                         'Close':values,'Volume':100.})

def test_known_band_flip_and_wilder_seed():
    frame=indicators(data([100.]*20+[110.,90.]))
    assert frame.event_atr.iloc[19]==2
    assert frame.supertrend.iloc[19]==104
    assert frame.st_direction.iloc[20]==1
    assert frame.st_direction.iloc[21]==-1

def test_prefix_invariance_and_no_final_confirmation():
    frame=data([100.]*40+list(100+15*np.sin(np.arange(120)/5)))
    full=indicators(frame)
    prefix=indicators(frame.iloc[:90])
    pd.testing.assert_frame_equal(full.iloc[:90],prefix)
    result=analyse_momentum(data([100.]*20+[110.,90.]),'TEST','1d')
    assert result['events'][0]['state']=='confirmed_close'
    assert result['events'][1]['state']=='provisional'
    assert result['current']['anchor_event']['index']==20
    json.dumps(result,allow_nan=False)

def test_excursions_long_short_and_incomplete():
    frame=indicators(data([100.]*25+[100.,110.,90.,100.]))
    long=outcome(frame,24,1,3)
    short=outcome(frame,24,-1,3)
    assert round(long['mae'],2)==.11 and round(long['mfe'],2)==.11
    assert not long['win'] and short['win']
    assert outcome(frame,24,1,4) is None

def test_outcome_cohort_precedes_anchor():
    frame=data(list(100+15*np.sin(np.arange(400)/5)))
    result=analyse_momentum(frame,'TEST','1d')
    anchor=result['current']['anchor_event']['index']
    modified=frame.copy()
    modified.loc[len(frame)-1,'Close']+=.1
    assert result['historical_outcomes']==analyse_momentum(modified,'TEST','1d')['historical_outcomes']
    assert result['age_matched_outcomes']==analyse_momentum(modified,'TEST','1d')['age_matched_outcomes']
    assert anchor<len(frame)-1
    assert all(r['cases']<len(result['events']) for r in result['historical_outcomes'])
    for row in result['historical_outcomes']:
        if row['cases']:
            assert row['success_rate_wilson_95'][0]<=row['success_rate']<=row['success_rate_wilson_95'][1]+1e-12
            q=row['return_quantiles']
            assert q['p10']<=q['p50']<=q['p90']
    for row in result['age_matched_outcomes']:
        assert row['wins']<=row['cases']
        assert row['trend_age_bars']==result['current']['bars_since_transition']
        assert row['evidence']=='insufficient_sample' or row['cases']>=20
