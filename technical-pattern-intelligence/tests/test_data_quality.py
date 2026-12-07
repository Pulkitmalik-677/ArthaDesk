import numpy as np
import pandas as pd
import pytest
import talib
from pattern_intelligence.data_quality import validate_candles, quality_report
from pattern_intelligence.features import _rsi


def candles():
    return pd.DataFrame({'Date':pd.date_range('2024-01-01',periods=3),
        'Open':[100.,101.,102.],'High':[102.,103.,104.],
        'Low':[99.,100.,101.],'Close':[101.,102.,103.],'Volume':[100.,100.,100.]})


@pytest.mark.parametrize('column,value',[('High',1.),('Low',200.),('Open',0.),('Volume',-1.),('Volume',np.nan),('Close',np.inf)])
def test_invalid_candles_are_rejected(column,value):
    data=candles();data.loc[1,column]=value
    with pytest.raises(ValueError):validate_candles(data)


def test_duplicate_time_rejected_and_zero_volume_disclosed():
    data=candles();data.loc[1,'Date']=data.Date.iloc[0]
    with pytest.raises(ValueError):validate_candles(data)
    data=candles();data.Volume=0
    assert quality_report(data)['zero_volume_bars']==3


def test_gap_warning_does_not_modify_history():
    data=candles();data.loc[2,['Open','High','Low','Close']]*=2
    before=data.copy(deep=True)
    assert quality_report(data)['large_opening_gaps'][0]['index']==2
    pd.testing.assert_frame_equal(data,before)


def test_wilder_rsi_matches_independent_talib_implementation():
    close=pd.Series(100+np.cumsum(np.random.default_rng(18).normal(size=500)))
    np.testing.assert_allclose(_rsi(close),talib.RSI(close.to_numpy(),timeperiod=14),atol=1e-10,equal_nan=True)
    np.testing.assert_allclose(_rsi(close.iloc[:100]),_rsi(close).iloc[:100],equal_nan=True)


def test_flat_rsi_is_explicitly_neutral_not_talib_zero():
    assert _rsi(pd.Series([100.]*30)).iloc[-1]==50
