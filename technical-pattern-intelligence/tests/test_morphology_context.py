"""Shadow names use trend before the pattern, not an older opposite regime."""
import numpy as np
import pandas as pd
import pytest

from pattern_intelligence.features import add_technical_features
from pattern_intelligence.patterns import PatternDetector
from pattern_intelligence.explanations import explain_signal
from pattern_intelligence.candlestick_review import prior_trend


def frame(prior='falling',shadow='lower'):
    close=np.arange(40,dtype=float)*(.2 if prior!='rising' else -.2)+(100 if prior!='rising' else 120)
    close[25:30]=[110,109,108,107,106] if prior=='falling' else [110,111,112,113,114] if prior=='rising' else [106]*5
    data=pd.DataFrame({'Date':pd.date_range('2026-10-01',periods=40),
        'Open':close-.1,'High':close+1,'Low':close-1,'Close':close,'Volume':1000.})
    base=close[29]
    data.loc[30,['Open','High','Low','Close']]=[base,base+.4,base-6,base+.2] if shadow=='lower' else [base,base+6,base-.4,base+.2]
    return data


def custom(data,index):
    detector=PatternDetector();detector._talib=None
    return {s.pattern:s for s in detector.detect_at(add_technical_features(data),index)}


@pytest.mark.parametrize('prior,shadow,expected',[
    ('falling','lower','Hammer'),('rising','lower','HangingMan'),
    ('falling','upper','InvertedHammer'),('rising','upper','ShootingStar')])
def test_recent_prior_context_overrides_opposite_ten_bar_move(prior,shadow,expected):
    data=frame(prior,shadow);features=add_technical_features(data)
    # The old policy's ten-bar sign deliberately conflicts with the local move.
    assert (features.trend_10.iloc[29]>0)==(prior=='falling')
    assert prior_trend(features,30,features.atr_20.iloc[29])['state']==prior
    assert expected in custom(data,30)


@pytest.mark.parametrize('shadow,expected',[('lower','LongLowerShadow'),('upper','LongUpperShadow')])
def test_sideways_shadow_shape_remains_direction_neutral(shadow,expected):
    data=frame('sideways',shadow);signal=custom(data,30)[expected]
    assert signal.expected_direction==0 and signal.role=='neutral'
    explanation=explain_signal(signal.to_dict(),add_technical_features(data).iloc[30])
    assert 'TA-Lib' not in str(explanation)


def test_warmup_retains_neutral_shape_without_inventing_prior_trend():
    data=frame().iloc[25:31].reset_index(drop=True)
    assert custom(data,5)['LongLowerShadow'].expected_direction==0


def test_future_bars_and_pattern_candle_do_not_change_preceding_context():
    data=frame();expected=custom(data,30)['Hammer']
    revised=data.copy()
    revised.loc[30,['High','Low','Close']]=[106.5,85.,106.3]
    revised.loc[31:,'Close']+=50
    revised.loc[31:,'High']=revised.loc[31:,'Close']+2
    revised.loc[31:,'Low']=revised.loc[31:,'Open']-2
    assert custom(revised,30)['Hammer'].expected_direction==expected.expected_direction
    assert 'Hammer' in custom(data.iloc[:31].copy(),30)
