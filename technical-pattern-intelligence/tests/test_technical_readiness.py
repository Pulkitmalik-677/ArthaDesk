import pandas as pd
import pytest

from pattern_intelligence.service import _market_history
from pattern_intelligence.workspace_snapshot import build_workspace_snapshot


def data(count=50):
    return pd.DataFrame({"Date":pd.date_range('2026-01-01',periods=count),"Open":100.,"High":102.,"Low":99.,"Close":101.,"Volume":1000.})


@pytest.mark.parametrize('symbol',['^NSEI','^NSEBANK'])
def test_spot_index_does_not_turn_proxy_volume_into_tradable_vwap(symbol):
    source=data();before=source.copy(deep=True)
    result=_market_history(source,symbol)
    assert (result.Volume==0).all() and result.vwap_20.isna().all()
    pd.testing.assert_frame_equal(source,before)
    assert result.Close.equals(source.Close)


def test_real_stock_keeps_provider_volume():
    result=_market_history(data(),'RELIANCE.NS')
    assert (result.Volume==1000).all() and result.vwap_20.iloc[-1]>0


def test_insufficient_atr_warmup_does_not_claim_bearish_initialization():
    history=data(8)
    snapshot=build_workspace_snapshot(history,{}, {'symbol':'RELIANCE.NS','interval':'1d','market_cache':{}})
    assert snapshot['regime']['supertrend'] is None
    assert snapshot['regime']['direction']==0 and snapshot['regime']['macd_aligned'] is None
