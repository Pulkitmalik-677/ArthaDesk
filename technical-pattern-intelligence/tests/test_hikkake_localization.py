import numpy as np
import pandas as pd
import pytest
import talib

from pattern_intelligence.chart_evidence import evidence_span
from pattern_intelligence.features import add_technical_features
from pattern_intelligence.patterns import PatternDetector


@pytest.mark.parametrize('name,count',[('CDLHIKKAKE',3),('CDLHIKKAKEMOD',4)])
def test_setup_and_three_bar_confirmation_spans(name,count):
    event={'pattern':'TA-Lib '+name,'bar_index':20,'ta_value':100,'ta_setup_index':20}
    span=evidence_span(event,None)
    assert span['start_index']==21-count and span['setup_end_index']==20
    assert span['confirmation_index'] is None
    event.update(bar_index=23,ta_value=200)
    span=evidence_span(event,None)
    assert span['start_index']==21-count and span['end_index']==23
    assert span['confirmation_index']==23 and span['scope']=='pattern_candles'
    event['bar_index']=24
    assert evidence_span(event,None)['scope']=='detection_candle_only'


def test_real_talib_outputs_retain_causal_setup_anchors():
    rng=np.random.default_rng(42)
    close=100+np.cumsum(rng.normal(0,1,220))
    open_=close+rng.normal(0,.5,len(close))
    frame=pd.DataFrame({'Date':pd.date_range('2025-01-01',periods=len(close)),
        'Open':open_,'Close':close,'High':np.maximum(open_,close)+rng.uniform(.1,1,len(close)),
        'Low':np.minimum(open_,close)-rng.uniform(.1,1,len(close)),'Volume':1000.})
    data=add_technical_features(frame);detector=PatternDetector();seen=0
    expected=talib.CDLHIKKAKE(data.Open.to_numpy(),data.High.to_numpy(),data.Low.to_numpy(),data.Close.to_numpy())
    for i in np.flatnonzero(expected):
        signal=next(s for s in detector.detect_at(data,int(i)) if s.pattern=='TA-Lib CDLHIKKAKE')
        assert signal.ta_value==expected[i]
        span=evidence_span({**signal.to_dict(),'bar_index':int(i)},data)
        assert span['scope']=='pattern_candles' and span['start_index']<=i-2
        if abs(expected[i])==200:
            assert 1<=i-signal.ta_setup_index<=3 and expected[signal.ta_setup_index]==expected[i]//2
        # Later candles cannot change this signal's start anchor.
        prefix=PatternDetector().detect_at(data.iloc[:i+1].copy(),int(i))
        other=next(s for s in prefix if s.pattern==signal.pattern)
        assert other.ta_setup_index==signal.ta_setup_index
        seen+=1
    assert seen>=5


@pytest.mark.parametrize('mirror',[False,True])
def test_modified_hikkake_four_candle_setup_and_later_confirmation(mirror):
    frame=pd.DataFrame({'Date':pd.date_range('2025-01-01',periods=35),
        'Open':100.,'High':101.,'Low':99.,'Close':100.,'Volume':1000.})
    frame.loc[20:24,['Open','High','Low','Close']]=[
        [100,120,80,101],[100,115,85,86],[100,110,90,101],[100,108,86,90],[105,115,100,112]]
    if mirror:
        frame[['Open','High','Low','Close']]=np.column_stack([
            200-frame.Open,200-frame.Low,200-frame.High,200-frame.Close])
    data=add_technical_features(frame);detector=PatternDetector()
    for index,code in [(23,100),(24,200)]:
        signal=next(s for s in detector.detect_at(data,index) if s.pattern=='TA-Lib CDLHIKKAKEMOD')
        assert signal.ta_value==(-code if mirror else code)
        assert signal.ta_setup_index==23
        span=evidence_span({**signal.to_dict(),'bar_index':index},data)
        assert span['start_index']==20 and span['end_index']==index
        assert span['bar_count']==index-19 and span['scope']=='pattern_candles'
