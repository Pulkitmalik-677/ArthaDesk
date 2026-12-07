import json

import pandas as pd

from pattern_intelligence.features import add_technical_features
from pattern_intelligence.service import PatternIntelligenceService, _merge_pattern_aliases


def event(pattern, timestamp=1, direction=1, source="transparent_rule"):
    return dict(pattern=pattern, canonical_pattern=pattern.replace("TA-Lib ", ""), chart_time=timestamp,
                expected_direction=direction, source=source, candidate_score=0.5,
                context_ready=False, selection_state="provisional_context")


def test_only_same_candle_equivalent_labels_are_merged():
    events = [event("Hammer"), event("TA-Lib Hammer", source="ta_lib"),
              event("Doji", direction=0), event("BullishHarami"), event("Hammer", timestamp=2)]
    result = _merge_pattern_aliases(events)
    assert len(result) == 4
    assert len(result[0]["matched_labels"]) >= 1
    hammer = next(item for item in result if item["canonical_pattern"] == "Hammer" and item["chart_time"] == 1)
    assert len(hammer["recognition_sources"]) == 2


def test_default_scan_covers_full_history_and_does_not_load_outcomes(monkeypatch):
    data = pd.DataFrame({"Date": pd.date_range("2026-01-01", periods=70),
                         "Open": 100., "High": 102., "Low": 98., "Close": 100., "Volume": 1000.})
    service = PatternIntelligenceService()
    service._load_visual_verifier = lambda: None
    def forbidden():
        raise AssertionError("Recognition must not load historical outcome models")
    service._load_saved_models = forbidden
    monkeypatch.setattr("pattern_intelligence.service.verify_pattern_image", lambda *args: {
        "status": "visual_disagrees", "expected_probability": 0.001,
    })
    result = service._scan_history("TEST", add_technical_features(data), "1d")
    json.dumps(result, allow_nan=False)
    assert result["bars_scanned"] == 70
    assert any(item["expected_direction"] == 0 for item in result["detected_signals"])
    assert min(item["bar_index"] for item in result["detected_signals"]) < 50
    assert all(item["vision_confirmation"]["status"] == "visual_disagrees" for item in result["detected_signals"])


def test_bearish_harami_is_not_mislabelled_as_dark_cloud_without_gap():
    from pattern_intelligence.patterns import PatternDetector
    data = pd.DataFrame({"Date": pd.date_range("2026-01-01", periods=3),
        "Open": [1246., 1246.5, 1247.8], "High": [1247., 1248.2, 1248.],
        "Low": [1245., 1246.5, 1247.], "Close": [1246.5, 1247.9, 1247.2], "Volume": 1000.})
    detected = PatternDetector().detect_at(add_technical_features(data), 2)
    names = {item.pattern for item in detected}
    assert "BearishHarami" in names
    assert "DarkCloudCover" not in names
