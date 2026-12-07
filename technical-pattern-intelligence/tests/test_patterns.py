import pandas as pd

from pattern_intelligence.features import add_technical_features
from pattern_intelligence.explanations import explain_signal
from pattern_intelligence.patterns import PatternDetector, _pattern_role
from pattern_intelligence.research import ResearchPolicy, build_event_ledger


def _history() -> pd.DataFrame:
    dates = pd.date_range("2024-01-01", periods=38, freq="B")
    rows = []
    for index, date in enumerate(dates):
        close = float(140 - index)
        rows.append({"Date": date, "Open": close + 0.4, "High": close + 0.8, "Low": close - 0.8, "Close": close, "Volume": 1_000 + index * 10})
    return pd.DataFrame(rows)


def test_detects_hammer_after_downtrend() -> None:
    history = _history()
    history.loc[30, ["Open", "High", "Low", "Close"]] = [105.0, 105.4, 98.0, 104.7]
    data = add_technical_features(history)
    signals = PatternDetector().detect_at(data, 30)
    assert any(signal.pattern == "Hammer" for signal in signals)


def test_detects_bullish_engulfing() -> None:
    history = _history()
    history.loc[29, ["Open", "High", "Low", "Close"]] = [106.0, 106.5, 102.5, 103.0]
    history.loc[30, ["Open", "High", "Low", "Close"]] = [102.5, 107.0, 102.0, 106.7]
    data = add_technical_features(history)
    signals = PatternDetector().detect_at(data, 30)
    assert any(signal.pattern == "BullishEngulfing" for signal in signals)


def test_detects_a_candle_pattern_before_twenty_one_bars() -> None:
    """Yearly and short intraday charts should not be blanked by a daily-only gate."""
    history = _history().iloc[:10].copy()
    history.loc[7, ["Open", "High", "Low", "Close"]] = [133.0, 133.5, 129.0, 130.0]
    history.loc[8, ["Open", "High", "Low", "Close"]] = [129.5, 134.0, 129.0, 133.6]
    data = add_technical_features(history)
    signals = PatternDetector().detect_at(data, 8)
    signal = next(signal for signal in signals if signal.pattern == "BullishEngulfing")
    assert signal.context_score == 0.5
    explanation = explain_signal(signal.to_dict(), data.iloc[8])
    assert any("not available yet" in item.lower() for item in explanation["context"])


def test_exposes_complete_talib_candlestick_library() -> None:
    available = PatternDetector().available_patterns()
    ta_lib_patterns = [pattern for pattern in available if pattern["source"] == "ta_lib"]
    assert len(ta_lib_patterns) == 61
    assert any(pattern["name"] == "TA-Lib CDLHAMMER" for pattern in ta_lib_patterns)


def test_pattern_role_distinguishes_momentum_from_indecision() -> None:
    assert _pattern_role("TA-Lib CDLMARUBOZU", "ta_lib_candlestick") == "momentum"
    assert _pattern_role("TA-Lib CDLBELTHOLD", "ta_lib_candlestick") == "reversal"
    assert _pattern_role("TA-Lib CDLSPINNINGTOP", "ta_lib_candlestick") == "neutral"


def test_event_ledger_only_uses_available_future_rows() -> None:
    history = _history()
    history.loc[30, ["Open", "High", "Low", "Close"]] = [105.0, 105.4, 98.0, 104.7]
    benchmark = history.copy()
    benchmark["Close"] = benchmark["Close"] * 1.01
    events = build_event_ledger({"TEST.NS": history}, benchmark, ResearchPolicy(horizon_sessions=5))
    assert not events.empty
    assert (pd.to_datetime(events["event_date"]) <= history["Date"].iloc[-7]).all()
    assert (pd.to_datetime(events["label_end"]) < history["Date"].iloc[-1]).all()


def test_benchmark_itself_cannot_generate_false_negative_only_outcomes():
    import pytest
    history=_history()
    with pytest.raises(ValueError,match="No pattern events"):
        build_event_ledger({"^NSEI":history},history)
