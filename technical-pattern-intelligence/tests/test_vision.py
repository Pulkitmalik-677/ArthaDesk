import pandas as pd
import numpy as np
import pytest

from pattern_intelligence.vision import expected_legacy_label, render_candle_window, verify_pattern_image


def test_vision_label_mapping_covers_directional_engulfing() -> None:
    assert expected_legacy_label({"pattern": "TA-Lib CDLENGULFING", "expected_direction": 1}) == "BullishEngulfing"
    assert expected_legacy_label({"pattern": "TA-Lib CDLENGULFING", "expected_direction": -1}) == "BearishEngulfing"


def test_vision_renderer_creates_fixed_real_candle_window() -> None:
    frame = pd.DataFrame(
        {
            "Date": pd.date_range("2025-01-01", periods=4, freq="D"),
            "Open": [10.0, 11.0, 10.5, 12.0],
            "High": [11.2, 11.4, 12.1, 12.5],
            "Low": [9.8, 10.2, 10.1, 11.7],
            "Close": [11.0, 10.5, 12.0, 12.4],
        }
    )
    assert render_candle_window(frame, 3, context_bars=4).size == (576, 384)


@pytest.mark.parametrize('classes,probabilities,expected_status',[
    (['Doji','Hammer'],[.6,.4],'visual_match'),
    (['Doji','Hammer','ShootingStar'],[.4,.3,.3],'visual_inconclusive'),
    (['Doji','Hammer'],[.3,.7],'visual_disagrees'),
    (['Hammer','ShootingStar'],[.6,.4],'visual_label_unavailable'),
])
def test_weak_agreement_is_not_reported_as_same_label_disagreement(classes,probabilities,expected_status):
    result=verify_pattern_image({'pipeline':None},pd.DataFrame(),0,
                                {'pattern':'Doji','expected_direction':0},
                                {0:(np.array(probabilities),classes)})
    assert result['status']==expected_status
