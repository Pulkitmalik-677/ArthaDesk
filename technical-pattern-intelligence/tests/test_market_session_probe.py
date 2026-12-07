"""The live session probe must distinguish source evidence from delivery."""
import copy
from datetime import date, datetime, timezone

import pytest

from scripts.check_market_session import (
    compare_observations, fetch_observation, inspect_market_payload, parse_args, session_movement,
)


def fixture(symbol="RELIANCE.NS"):
    start = int(datetime(2026, 11, 2, 3, 45, tzinfo=timezone.utc).timestamp())
    candles = [{"time": start + i * 900, "open": 100 + i, "high": 102 + i,
                "low": 99 + i, "close": 101 + i} for i in range(7)]
    index = symbol.startswith("^")
    return {"analysis": {"symbol": symbol, "interval": "15m", "provider": "test",
        "market_cache": {"status": "refreshed", "provider": "test", "provider_observed_at_utc": "2026-11-02T05:15:01+00:00"},
        "volume_policy": {"mode": "unsupported_spot_index" if index else "provider_volume"},
        "workspace_snapshot": {"symbol": symbol, "interval": "15m", "analysis_index": 5, "forming_index": 6,
            "references": [{"start_index": 1, "end_index": 5}], "levels": [],
            "regime": {"supertrend": 100., "direction": 1, "macd_histogram": 1.2, "close": 106.,
                       "rolling_vwap_20": None, "event_anchored_vwap": None, "anchor_index": 1},
            "history": {"forecast_probability": None}},
        "data_assurance": {"forecast_status": "not_deployed", "recognition_accuracy_status": "independent_labels_required"}},
        "chart": {"candles": candles, "volume": [{"time": c["time"], "value": 0 if index else 100} for c in candles],
            "inspection": [{"time": c["time"], "supertrend": 100., "st_direction": 1, "macd_histogram": 1.2} for c in candles],
            "vwap_20": []}}


NOW = datetime(2026, 11, 2, 5, 16, tzinfo=timezone.utc)


def inspect(payload):
    return inspect_market_payload(payload, payload["analysis"]["symbol"], "15m", date(2026, 11, 2), NOW)


def test_session_probe_preserves_actual_five_candles_and_final_boundary():
    payload = fixture(); before = copy.deepcopy(payload)
    result = inspect(payload)
    assert result["passed"] and result["feed_health"]["status"] == "recent_bar"
    assert [c["index"] for c in result["historical_interpretation"]["last_five"]] == [1, 2, 3, 4, 5]
    assert result["latest_source_bar"]["time"] == payload["chart"]["candles"][-1]["time"]
    assert result["model_boundary"]["recognition_accuracy_status"] == "independent_labels_required"
    assert payload == before


def test_probe_fails_final_bar_leak_or_indicator_disagreement():
    payload = fixture(); payload["analysis"]["workspace_snapshot"]["analysis_index"] = 6
    payload["analysis"]["workspace_snapshot"]["regime"]["supertrend"] = 101
    result = inspect(payload)
    assert not result["technical_integrity_passed"]
    assert any("not excluded" in message for message in result["failures"])
    assert any("Supertrend disagrees" in message for message in result["failures"])


def test_probe_respects_field_specific_display_rounding_without_masking_disagreement():
    payload = fixture()
    regime = payload["analysis"]["workspace_snapshot"]["regime"]
    regime.update(supertrend=100.00499, macd_histogram=1.200049, close=106.000049)
    assert inspect(payload)["technical_integrity_passed"]
    regime["macd_histogram"] = 1.2002
    assert any("MACD histogram" in message for message in inspect(payload)["failures"])


def test_probe_rejects_index_proxy_volume_and_vwap():
    payload = fixture("^NSEI")
    assert inspect(payload)["passed"]
    payload["chart"]["volume"][-1]["value"] = 1
    payload["analysis"]["workspace_snapshot"]["regime"]["rolling_vwap_20"] = 100
    result = inspect(payload)
    assert any("proxy volume" in message for message in result["failures"])
    assert any("volume-weighted" in message for message in result["failures"])


def test_probe_separates_feed_failure_from_technical_integrity():
    payload = fixture(); payload["analysis"]["market_cache"]["status"] = "stale_cache_fallback"
    result = inspect(payload)
    assert result["delivery_passed"] and result["technical_integrity_passed"]
    assert not result["source_checks_passed"] and not result["passed"]


def test_observation_receipt_is_not_price_change_but_volume_revision_counts():
    previous = inspect(fixture()); current = copy.deepcopy(previous)
    current["checked_at_utc"] = "2026-11-02T05:17:00+00:00"
    current["provider_observed_at_utc"] = "2026-11-02T05:17:00+00:00"
    assert compare_observations(previous, current) == "unchanged"
    current["latest_source_bar"]["volume"] += 5
    assert compare_observations(previous, current) == "bar_revision"
    current["latest_source_bar"]["time"] += 900
    assert compare_observations(previous, current) == "new_bar"
    current["latest_source_bar"]["time"] -= 1800
    assert compare_observations(previous, current) == "source_regressed"


def test_old_source_revision_counts_separately_from_latest_candle():
    previous = inspect(fixture()); current = copy.deepcopy(previous)
    current["source_sha256"] = "changed"
    assert compare_observations(previous, current) == "history_changed"
    current["symbol"] = "TCS.NS"
    assert compare_observations(previous, current) == "scope_changed"


def test_session_movement_uses_ist_dates_and_previous_source_close():
    candles = [
        {"time": int(datetime(2026, 10, 30, 9, 45, tzinfo=timezone.utc).timestamp()), "open": 98, "high": 100, "low": 97, "close": 100},
        {"time": int(datetime(2026, 11, 2, 3, 45, tzinfo=timezone.utc).timestamp()), "open": 101, "high": 103, "low": 100, "close": 102},
        {"time": int(datetime(2026, 11, 2, 4, 0, tzinfo=timezone.utc).timestamp()), "open": 102, "high": 104, "low": 101, "close": 103},
    ]
    result = session_movement(candles, date(2026, 11, 2))
    assert result["observed_bars"] == 2 and result["previous_source_session_close"] == 100
    assert result["previous_close_to_latest_pct"] == 3
    assert not result["latest_source_bar_completion_verified"]


def test_http_failure_is_not_a_successful_source_check(monkeypatch):
    class Session:
        def __enter__(self): return self
        def __exit__(self, *args): return False
        def get(self, *args, **kwargs):
            return type("Response", (), {"status_code": 503})()
    monkeypatch.setattr("scripts.check_market_session.requests.Session", Session)
    row = fetch_observation(8037, "RELIANCE.NS", "5d", "15m", date(2026, 11, 2))
    assert not row["passed"] and not row["delivery_passed"] and row["http_status"] == 503


@pytest.mark.parametrize("arguments", [["--workers", "3"], ["--cycles", "0"], ["--symbols", "BTC-USD"], ["--seconds", "1"]])
def test_probe_cli_is_local_bounded_and_indian(arguments):
    with pytest.raises(SystemExit):
        parse_args(arguments)


def test_cli_defaults_match_current_indian_test_scope():
    args = parse_args([])
    assert args.port == 8037 and args.cycles == 2 and args.workers == 2
    assert args.symbols == ["^NSEI", "^NSEBANK", "RELIANCE.NS", "TCS.NS", "HDFCBANK.NS"]
