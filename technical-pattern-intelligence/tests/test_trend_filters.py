import numpy as np
import pandas as pd
from pattern_intelligence.trend_filters import trend_indicators,filter_flags

def test_filters_are_causal_and_warmup_not_backfilled():
    prices=100+np.arange(260)*.1+np.sin(np.arange(260))
    frame=pd.DataFrame({'Date':pd.date_range('2020-01-01',periods=260),'Open':prices,'High':prices+1,'Low':prices-1,'Close':prices,'Volume':0.})
    full=trend_indicators(frame);prefix=trend_indicators(frame.iloc[:230])
    pd.testing.assert_frame_equal(full.iloc[:230],prefix)
    assert full.ema_200.iloc[:199].isna().all()
    flags=filter_flags(full.iloc[-1],1)
    assert flags['ema50_aligned'] and flags['ema200_aligned']
    assert not filter_flags(full.iloc[50],1)['ema200_aligned']
