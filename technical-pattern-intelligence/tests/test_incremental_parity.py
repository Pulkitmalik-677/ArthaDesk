import copy
import numpy as np
import pandas as pd

from pattern_intelligence.features import add_technical_features
from pattern_intelligence.service import PatternIntelligenceService


def make_service(tmp_path,incremental):
    service=PatternIntelligenceService(artifacts_dir=tmp_path)
    service._load_visual_verifier=lambda:None
    service._load_reviewed_model=lambda:None
    service.incremental_enabled=incremental
    return service


def test_tail_revision_append_and_earlier_correction_equal_full_replay(tmp_path):
    close=100+np.sin(np.arange(88)*.5)*4
    raw=pd.DataFrame({"Date":pd.date_range("2026-01-01",periods=88),
        "Open":close-.3,"High":close+1,"Low":close-1,"Close":close,"Volume":1000.})
    fast=make_service(tmp_path/"fast",True);oracle=make_service(tmp_path/"full",False)
    fast._scan_history("TEST.NS",add_technical_features(raw.iloc[:85].copy()),"1d")
    for frame in (raw.iloc[:85].copy(),raw.copy(),raw.copy()):
        if len(frame)==85:frame.loc[84,"Close"]-=.2
        elif frame is not None and len(oracle._scan_cache):frame.loc[70,"Close"]-=.2
        history=add_technical_features(frame)
        actual=fast._scan_history("TEST.NS",history,"1d")
        expected=oracle._scan_history("TEST.NS",history,"1d")
        for key in ("detected_signals","recognition_observations","level_analysis","momentum_analysis","window_analysis"):
            assert actual[key]==expected[key],key
        assert actual["processing"]["historical_bars_reused"]>0


def test_shifted_history_replays_instead_of_reusing_wrong_bar_indices(tmp_path):
    close=100+np.sin(np.arange(50))
    raw=pd.DataFrame({"Date":pd.date_range("2026-01-01",periods=50),
        "Open":close,"High":close+1,"Low":close-1,"Close":close,"Volume":1000.})
    service=make_service(tmp_path,True)
    service._scan_history("TEST.NS",add_technical_features(raw),"1d")
    output=service._scan_history("TEST.NS",add_technical_features(raw.iloc[1:].reset_index(drop=True)),"1d")
    assert output["processing"]["historical_bars_reused"]==0
