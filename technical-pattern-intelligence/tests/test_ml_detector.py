import pandas as pd

from pattern_intelligence.features import add_technical_features
from pattern_intelligence.ml_detector import DETECTION_FEATURE_COLUMNS, window_signature


def test_window_signature_is_complete() -> None:
    dates = pd.date_range("2024-01-01", periods=30, freq="B")
    prices = pd.Series(range(100, 130), dtype=float)
    frame = pd.DataFrame(
        {
            "Date": dates,
            "Open": prices,
            "High": prices + 2,
            "Low": prices - 2,
            "Close": prices + 1,
            "Volume": 1_000,
        }
    )
    signature = window_signature(add_technical_features(frame), 25)
    assert set(signature) == set(DETECTION_FEATURE_COLUMNS)
