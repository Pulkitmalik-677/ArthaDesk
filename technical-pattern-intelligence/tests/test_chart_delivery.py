"""The chart reply is encoded once, byte for byte as before, and several instruments stay cached."""
from datetime import datetime, timezone

import pandas as pd
import pytest
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse

from pattern_intelligence import api
from pattern_intelligence.service import PatternIntelligenceService, _market_history


def frame(step):
    dates = pd.date_range("2026-01-01", periods=60, freq="D")
    return pd.DataFrame({"Date": dates, "Open": [100.0 + n % 7 + step for n in range(60)], "High": [104.0 + n % 7 + step for n in range(60)],
                         "Low": [97.0 + n % 7 + step for n in range(60)], "Close": [99.0 + n % 7 + n % 3 + step for n in range(60)],
                         "Volume": [1000.0 + n for n in range(60)]})


def test_five_instruments_in_turn_are_each_scanned_once():
    service = PatternIntelligenceService()
    histories = {f"S{n}.NS": _market_history(frame(n), f"S{n}.NS") for n in range(5)}
    first = {symbol: service._scan_history(symbol, history, "1d") for symbol, history in histories.items()}
    for symbol, history in histories.items():
        assert service._scan_history(symbol, history, "1d") is first[symbol]
    assert service.analysis_work.status()["completed"] == 5


def test_the_chart_route_sends_the_same_bytes_as_the_default_encoder(monkeypatch):
    reply = {"as_of": datetime(2026, 12, 8, tzinfo=timezone.utc), "name": "Nestlé ₹", "values": [1, 2.5, None, True]}
    monkeypatch.setattr(api.service, "chart_symbol", lambda *args: reply)
    response = api.chart_route("RELIANCE.NS", period="2y", interval="1d")
    assert response.body == JSONResponse(jsonable_encoder(reply)).body
    assert response.media_type == "application/json"
    [route] = [r for r in api.app.routes if getattr(r, "path", "") == "/api/chart/{symbol}"]
    assert route.endpoint is api.chart_route


def test_a_value_json_cannot_carry_is_still_refused(monkeypatch):
    monkeypatch.setattr(api.service, "chart_symbol", lambda *args: {"price": float("nan")})
    with pytest.raises(ValueError):
        api.chart_route("RELIANCE.NS", period="2y", interval="1d")
