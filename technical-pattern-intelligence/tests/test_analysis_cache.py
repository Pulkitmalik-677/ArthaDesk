import pandas as pd

from pattern_intelligence.service import PatternIntelligenceService


def test_analysis_cache_reuses_identical_bars_and_invalidates_revisions():
    service = PatternIntelligenceService()
    bars = pd.DataFrame({"Date": pd.date_range("2026-01-01", periods=2),
                         "Open": [100.0, 101.0], "High": [102.0, 103.0],
                         "Low": [99.0, 100.0], "Close": [101.0, 102.0],
                         "Volume": [1000.0, 1200.0]})
    key = service._scan_key("AAPL", bars, "1d", None)
    saved = {"cached": True}
    service._scan_cache[key] = saved
    assert service._scan_history("AAPL", bars.copy(), "1d") is saved
    revised = bars.copy()
    revised.loc[1, "Close"] = 102.5
    assert service._scan_key("AAPL", revised, "1d", None) != key
