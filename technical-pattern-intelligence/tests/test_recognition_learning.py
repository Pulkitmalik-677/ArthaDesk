import json
from pathlib import Path
import numpy as np
import pandas as pd
import pytest

from pattern_intelligence.recognition_learning import features, predict_reviewed, train_reviewed_model
from pattern_intelligence.market_data import normalise_ohlcv
from pattern_intelligence.features import _rsi


def test_unreviewed_data_cannot_train(monkeypatch):
    monkeypatch.setattr(Path,"read_text",lambda *a,**k:json.dumps({"samples":[{"reviewed":False}]*200}))
    with pytest.raises(ValueError,match="independently reviewed"):
        train_reviewed_model("unreviewed.json","unused.joblib")


def test_missing_model_abstains():
    assert predict_reviewed(None,pd.DataFrame())["status"]=="not_available"


def test_invalid_ohlc_fails_before_classification():
    data=pd.DataFrame({"Date":pd.date_range("2026-01-01",periods=40),"Open":110.,"High":105.,"Low":99.,"Close":102.,"Volume":100.})
    with pytest.raises(ValueError,match="Invalid OHLC"):
        features(data)
    with pytest.raises(ValueError,match="Invalid OHLC"):
        normalise_ohlcv(data)


def test_rsi_edge_cases_remain_defined_after_warmup():
    assert _rsi(pd.Series(np.arange(20,dtype=float))).iloc[-1]==100.
    assert _rsi(pd.Series(np.arange(20,0,-1,dtype=float))).iloc[-1]==0.
    assert _rsi(pd.Series([100.]*20)).iloc[-1]==50.
    assert pd.isna(_rsi(pd.Series([100.]*20)).iloc[3])
