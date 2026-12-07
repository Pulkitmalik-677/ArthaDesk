"""No network/files: defend against yfinance's process-global result sharing."""
from concurrent.futures import ThreadPoolExecutor
import sys
import time
from types import SimpleNamespace

import pandas as pd
import pytest

from pattern_intelligence import market_data


def raw_frame(symbol, close=10):
    frame = pd.DataFrame({"Open": [10, 10], "High": [15, 15], "Low": [5, 5],
                          "Close": [close, close], "Volume": [100, 100]},
                         index=pd.date_range("2026-10-01", periods=2))
    frame.columns = pd.MultiIndex.from_tuples([(key, symbol) for key in frame.columns])
    return frame


def test_downloads_for_different_clients_are_serialized(monkeypatch):
    active = 0
    maximum = 0
    def download(**kwargs):
        nonlocal active, maximum
        active += 1
        maximum = max(maximum, active)
        time.sleep(.02)
        result = raw_frame(kwargs["tickers"], 10 if kwargs["tickers"] == "RELIANCE.NS" else 12)
        active -= 1
        return result
    monkeypatch.setitem(sys.modules, "yfinance", SimpleNamespace(download=download, set_tz_cache_location=lambda path: None))
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(market_data.YahooMarketData()._download, symbol, "5d", "15m")
                   for symbol in ["RELIANCE.NS", "HDFCBANK.NS"]]
        values = [future.result().Close.iloc[-1] for future in futures]
    assert maximum == 1
    assert values == [10, 12]


def test_foreign_or_multiple_ticker_columns_cannot_be_cached(monkeypatch):
    monkeypatch.setitem(sys.modules, "yfinance", SimpleNamespace(
        download=lambda **kwargs: raw_frame("HDFCBANK.NS"), set_tz_cache_location=lambda path: None))
    monkeypatch.setattr(market_data.time, "sleep", lambda seconds: None)
    with pytest.raises(RuntimeError, match="does not match"):
        market_data.YahooMarketData()._download("RELIANCE.NS", "5d", "15m")
